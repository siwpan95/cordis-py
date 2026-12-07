"""A3 工具：`dse ai test`（回归脚本骨架）与 `dse ai i18n`（增量翻译）。"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from .. import graph
from ..loader import load_project, load_yaml
from ..sdk import load_dict
from ..modes import resolve_goto

_KEY = re.compile(r"\{([A-Za-z0-9_.]+)\}")


# ------------------------------------------------------------ ai test

def _choice_index(scene: dict, target: str) -> int | None:
    for i, choice in enumerate(scene.get("choices") or []):
        if not isinstance(choice, dict):
            continue
        goto = choice.get("goto")
        candidates: list[str] = []
        if isinstance(goto, str):
            candidates = [resolve_goto(goto)]
        elif isinstance(goto, dict) and isinstance(goto.get("call"), str):
            candidates = [goto["call"]]
        elif isinstance(goto, list):
            candidates = [str(item.get("to")) for item in goto if isinstance(item, dict)]
        if target in candidates:
            return i + 1
    return None


def build_scripts(root: str | Path) -> dict[str, dict]:
    """为每个结局生成最短路径脚本（mode 出边/隧道无法脚本化时给说明）。"""
    project = load_project(root)
    report = graph.analyze(project.dict, project.entry)
    result: dict[str, dict] = {}
    for ending in sorted(report.get("endings") or []):
        path = graph.shortest_path(project.dict, project.entry, ending)
        if not path:
            result[ending] = {"script": "", "command": "", "note": "不可达（先用 dse explain 查）"}
            continue
        indices: list[str] = []
        note = ""
        for current, nxt in zip(path, path[1:]):
            index = _choice_index(project.dict.get(current) or {}, nxt)
            if index is None:
                note = f"路径 {current} -> {nxt} 不是普通选项（mode/隧道），需人工补脚本"
                break
            indices.append(str(index))
        script = ",".join(indices)
        command = f'dse test --script "{script}" --expect-scene {ending}' if not note else ""
        result[ending] = {"script": script, "command": command, "note": note}
    return result


# ------------------------------------------------------------ ai i18n

def extract_texts(scenes: dict) -> dict[str, str]:
    """与 `dse i18n-extract` 同口径：text/title/choices[].text/extraText[].text。"""
    extracted: dict[str, str] = {}
    for sid, scene in scenes.items():
        if not isinstance(scene, dict):
            continue
        for field in ("text", "title"):
            value = scene.get(field)
            if isinstance(value, str) and value.strip() and "@" not in value:
                extracted[f"{sid}.{field}"] = value
        for i, choice in enumerate(scene.get("choices") or []):
            if isinstance(choice, dict):
                value = choice.get("text")
                if isinstance(value, str) and value.strip() and "@" not in value:
                    extracted[f"{sid}.choices.{i}"] = value
        for j, seg in enumerate(scene.get("extraText") or []):
            if isinstance(seg, dict):
                value = seg.get("text")
                if isinstance(value, str) and value.strip() and "@" not in value:
                    extracted[f"{sid}.extraText.{j}"] = value
    return extracted


def run_i18n(root: str | Path, locale: str, provider, *, dry_run: bool = False) -> int:
    root = Path(root)
    scenes = load_dict(root)["dict"]
    sources = extract_texts(scenes)
    out_path = root / "i18n" / f"{locale}.yml"
    existing: dict = {}
    if out_path.is_file():
        loaded = load_yaml(out_path)
        if isinstance(loaded, dict):
            existing = {str(k): str(v) for k, v in loaded.items()}

    pending = {
        key: source for key, source in sources.items()
        if existing.get(key) in (None, "", source)
    }
    translations = provider.translate(pending, locale) if pending else {}
    merged: dict[str, str] = {}
    for key, source in sources.items():
        value = existing.get(key)
        merged[key] = value if value not in (None, "", source) else translations.get(key, source)
    orphans = sorted(key for key in existing if key not in sources)

    header = (
        f"# dse ai i18n 生成 · locale: {locale}\n"
        f"# 共 {len(merged)} 条（本次翻译 {len(pending)} 条）；"
        f"内容里以 @key@ 引用，dse.yml 的 i18n.locales.{locale} 挂本表\n"
    )
    body = yaml.safe_dump(merged, allow_unicode=True, sort_keys=True, width=120)
    if orphans:
        body += "\n# ---- 已下线的 key（源内容已删除，确认后手动清理）----\n"
        body += "".join(f"# {key}: {existing[key]!r}\n" for key in orphans)
    if dry_run:
        print(header + body)
        return 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(header + body, encoding="utf-8")
    print(f"已翻译 {len(pending)} 条 / 共 {len(merged)} 条 → {out_path}")
    return 0
