"""PackSpec —— AI 生成内容包的中间表示（P3 / CONTRACT 附录 A）。

只描述「要什么」，不描述怎么走：场景数、语气、状态字段、结局约束、模式/插件依赖、seed。
同一 spec + seed 的结构必须可复现（stub 与真实 provider 的 prompt 都带 seed）。
"""

from __future__ import annotations

import re
from pathlib import Path

from ..loader import load_yaml

_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
_ENDING_IDS = re.compile(r"^s\d+$")  # 保留给生成器的中间场景

DEFAULT_SPEC = {
    "id": "",
    "name": "",
    "targetScenes": 12,
    "tone": "克制、留白",
    "state": {},
    "endings": [],
    "requires": {"modes": ["normal"], "plugins": []},
    "seed": 0,
}


def load_spec(path: str | Path) -> dict:
    """读取 spec 文件（允许顶层包一层 ``spec:``），返回规范化后的 dict。"""
    raw = load_yaml(Path(path))
    if isinstance(raw, dict) and "spec" in raw:
        raw = raw["spec"]
    if not isinstance(raw, dict):
        raise ValueError("PackSpec 必须是对象（或 {spec: {...}}）")
    problems = validate_spec(raw)
    if problems:
        raise ValueError("PackSpec 不合法:\n" + "\n".join(f"  - {p}" for p in problems))
    return normalize_spec(raw)


def normalize_spec(raw: dict) -> dict:
    """补齐缺省值并统一类型（state 支持 {k: {initial: v}} 与 {k: v} 两种写法）。"""
    spec = {**DEFAULT_SPEC, **raw}
    spec["id"] = str(spec["id"]).strip()
    spec["name"] = str(spec["name"]).strip() or spec["id"]
    spec["targetScenes"] = int(spec.get("targetScenes") or 12)
    spec["tone"] = str(spec.get("tone") or DEFAULT_SPEC["tone"])
    spec["seed"] = int(spec.get("seed") or 0)
    state = {}
    for key, value in (spec.get("state") or {}).items():
        state[str(key)] = value.get("initial") if isinstance(value, dict) and "initial" in value else value
    spec["state"] = state
    endings = []
    for item in spec.get("endings") or []:
        endings.append({"id": str(item.get("id")), "intent": str(item.get("intent") or "")})
    spec["endings"] = endings
    requires = spec.get("requires") or {}
    spec["requires"] = {
        "modes": [str(m) for m in requires.get("modes") or ["normal"]],
        "plugins": [str(p) for p in requires.get("plugins") or []],
    }
    return spec


def validate_spec(raw: dict) -> list[str]:
    """结构校验；返回人类可读问题列表（空 = 通过）。"""
    problems: list[str] = []
    if not isinstance(raw, dict):
        return ["spec 不是对象"]
    spec_id = str(raw.get("id") or "")
    if not _ID_RE.match(spec_id):
        problems.append(f'id "{spec_id}" 不符合命名规范（小写字母开头，仅 a-z 0-9 _ -）')
    name = raw.get("name")
    if name is not None and not isinstance(name, str):
        problems.append("name 必须是字符串")
    target = raw.get("targetScenes")
    if target is not None and (not isinstance(target, int) or isinstance(target, bool) or not 1 <= target <= 200):
        problems.append("targetScenes 必须是 1..200 的整数")
    if raw.get("seed") is not None and (not isinstance(raw.get("seed"), int) or isinstance(raw.get("seed"), bool)):
        problems.append("seed 必须是整数")
    state = raw.get("state")
    if state is not None and not isinstance(state, dict):
        problems.append("state 必须是对象")
    endings = raw.get("endings")
    if not isinstance(endings, list) or not endings:
        problems.append("endings 必须是非空数组（每个结局 id + intent）")
        endings = []
    seen: set[str] = set()
    for i, item in enumerate(endings):
        if not isinstance(item, dict):
            problems.append(f"endings[{i}] 必须是对象")
            continue
        ending_id = str(item.get("id") or "")
        if not _ID_RE.match(ending_id):
            problems.append(f'endings[{i}].id "{ending_id}" 不符合命名规范')
        elif _ENDING_IDS.match(ending_id):
            problems.append(f'endings[{i}].id "{ending_id}" 与生成器中间场景 s<数字> 冲突')
        if ending_id in seen:
            problems.append(f'endings[{i}].id "{ending_id}" 重复')
        seen.add(ending_id)
        if not str(item.get("intent") or "").strip():
            problems.append(f"endings[{i}].intent 不能为空")
    requires = raw.get("requires")
    if requires is not None and not isinstance(requires, dict):
        problems.append("requires 必须是对象")
    elif isinstance(requires, dict):
        for key in ("modes", "plugins"):
            value = requires.get(key)
            if value is not None and (
                not isinstance(value, list) or not all(isinstance(x, str) for x in value)
            ):
                problems.append(f"requires.{key} 必须是字符串数组")
        from ..modes import mode_names

        for mode in requires.get("modes") or []:
            if mode not in mode_names():
                problems.append(f'requires.modes 引用了未注册的模式 "{mode}"')
    return problems
