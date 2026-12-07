"""工程加载器：dse.yml + YAML 内容包 → 场景字典。

移植自 dse-core(Node) lib/dict.mjs。与 Node 版的差异：内容包从 ESM
模块改为 **YAML 数据文件**（pack 元数据 + scenes 字典同文件），因此不
需要 import 任何用户代码。

YAML 内容包结构::

    pack: { id: starter, name: 启程, entry: start }   # 元数据（可选）
    scenes:
      start: { title: ..., text: ..., choices: [...] }
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .manifest import normalize_manifest


def _allow_external() -> bool:
    """是否放行工程目录外的内容包路径（显式逃生口，缺省拒绝）。

    两个入口等价：``load_project(root, allow_external_packs=True)`` 或
    环境变量 ``DSE_ALLOW_EXTERNAL_PACKS=1``（CLI 的全局
    ``--allow-external-packs`` 开关即写后者）。
    """
    return os.environ.get("DSE_ALLOW_EXTERNAL_PACKS", "").lower() in ("1", "true", "yes")


def resolve_pack_path(root: Path, rel: str, *, allow_external: bool | None = None) -> Path:
    """内容包相对路径 → 绝对路径，并执行**工程目录白名单**校验。

    白名单统一收口在 loader（盘点 B1：此前只在运行时装配链
    ``SceneService._resolve_inside`` 兑现，check/info/packs/graph/export-html/
    analyze/i18n-extract 等离线链路缺校验，实测可读取工程目录外任意 YAML）。
    """
    if allow_external is None:
        allow_external = _allow_external()
    root = root.resolve()
    path = (root / rel).resolve()
    if not allow_external and not path.is_relative_to(root):
        raise ValueError(
            f"内容包路径越出工程目录: {rel}"
            f"（只读白名单；确需外部共享包可用 --allow-external-packs 或 DSE_ALLOW_EXTERNAL_PACKS=1）"
        )
    return path


@dataclass
class LoadedProject:
    """一个已加载的引擎工程（dse.yml + 全部内容包合并结果）。"""

    root: Path
    dict: dict                       # 合并后的场景字典（同 ID 后者覆盖前者）
    ids: list                        # 场景 ID 列表（合并序）
    pack_files: list                 # 内容包相对路径列表（顺序即覆盖优先级）
    entry: str                       # 入口场景 ID
    manifests: list = field(default_factory=list)  # 各内容包的规范化 manifest


def load_yaml(path: str | Path) -> dict:
    """读取 YAML 文件；空文件返回 {}。语法错误带 `file:line:column` 定位。"""
    path = Path(path)
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        where = f"{path}:{mark.line + 1}:{mark.column + 1}" if mark else str(path)
        raise ValueError(f"{where}: YAML 语法错误: {exc.problem or exc}") from exc


def locate_manifest_entry(manifest_path: str | Path, plugin_id: str) -> int | None:
    """在 dse.yml 里定位 `- id: <plugin_id>` 的行号（1 起）；找不到返回 None。"""
    path = Path(manifest_path)
    if not path.is_file():
        return None
    pattern = re.compile(rf"^\s*-\s+id:\s*{re.escape(plugin_id)}\s*$")
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if pattern.match(line):
            return line_no
    return None


def read_plugin_config(manifest, plugin_id: str) -> dict:
    """从 dse.yml 插件清单里取出指定 id 的 config（找不到返回 {}）。"""
    entries = manifest if isinstance(manifest, list) else []
    for item in entries:
        if isinstance(item, dict) and item.get("id") == plugin_id:
            return item.get("config") or {}
    return {}


def load_pack_file(path: str | Path) -> tuple[dict, dict]:
    """读取一个 YAML 内容包 → (manifest_raw, scenes)。"""
    data = load_yaml(path)
    if not isinstance(data, dict):
        raise ValueError(f"内容包 {path} 顶层必须是对象（pack / scenes 两个键）")
    scenes = data.get("scenes") or {}
    if not isinstance(scenes, dict):
        raise ValueError(f"内容包 {path} 的 scenes 必须是「场景 ID → 场景定义」的对象")
    return data.get("pack") or {}, scenes


def load_project(root: str | Path, *, allow_external_packs: bool | None = None) -> LoadedProject:
    """加载整个工程：dse.yml + 全部内容包（路径白名单见 resolve_pack_path）。"""
    root = Path(root)
    manifest = load_yaml(root / "dse.yml")
    if not isinstance(manifest, list):
        raise ValueError(f"{root / 'dse.yml'} 必须是插件条目列表")
    scenes_cfg = read_plugin_config(manifest, "scenes")
    engine_cfg = read_plugin_config(manifest, "engine")
    pack_files = list(scenes_cfg.get("packs") or [])

    merged: dict = {}
    manifests = []
    for rel in pack_files:
        path = resolve_pack_path(root, rel, allow_external=allow_external_packs)
        if not path.is_file():
            raise FileNotFoundError(f"内容包不存在: {rel}（相对于 {root}）")
        raw, pack_scenes = load_pack_file(path)
        manifests.append(normalize_manifest(raw, rel, pack_scenes))
        merged.update(pack_scenes)  # 同 ID 后者覆盖前者（与 scenes 插件叠加语义一致）

    return LoadedProject(
        root=root,
        dict=merged,
        ids=list(merged.keys()),
        pack_files=pack_files,
        entry=engine_cfg.get("entry") or "start",
        manifests=manifests,
    )


def scene_chars(scene: dict) -> int:
    """场景正文长度（title + text + 各选项文本），与校验器口径一致。"""
    choices = (scene or {}).get("choices") or []
    return (
        len((scene or {}).get("title") or "")
        + len((scene or {}).get("text") or "")
        + sum(len(c.get("text") or "") for c in choices)
    )
