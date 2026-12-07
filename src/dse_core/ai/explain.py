"""`dse explain`：把 check / doctor / traverse / coverage 的报错翻成人话 + 修复建议。

确定性规则实现（不依赖 provider）：CI 断网可跑，结论可复现。
只读，不改任何文件。
"""

from __future__ import annotations

from pathlib import Path

from ..loader import load_project
from ..plugins.scenes import find_dangling, validate_scenes
from ..schema import validate_pack

_RULES = [
    ("场景不存在", "跳转目标没有定义", "检查 goto 拼写；确认目标所在内容包已挂进 dse.yml 的 scenes.packs"),
    ("未定义的场景跳转", "跳转目标没有定义", "检查 goto 拼写；确认目标所在内容包已挂进 scenes.packs"),
    ("选项 ->", "跳转目标没有定义", "检查该选项的 goto 拼写；目标场景可能还没写或包没挂载"),
    ("悬空", "跳转目标没有定义", "检查 goto 拼写；确认目标所在内容包已挂进 scenes.packs"),
    ("无可用去向", "所有选项的 if 条件在当前状态下都为假", "检查 state.initial 初值、if 表达式与 visits 计数；或补一个无条件出口"),
    ("requires.plugins", "内容声明的插件没有装配", "在 dse.yml 追加对应 `- id: <插件>`（或 dse new 时自动装配）"),
    ("requires.state", "内容用到的状态字段没有预声明", "在 dse.yml 的 state.initial 里补该字段（dse new / ai generate 会自动补）"),
    ("未注册的模式", "mode 不在模式注册表里", "改用 normal/battle/trade/diary/dialogue，或先安装接管该 mode 的插件"),
    ("条件表达式", "if / when 表达式求值失败", "只允许字面量、状态路径、比较与 and/or/not；禁止函数调用与下划线属性"),
    ("快照恢复失败", "状态快照无法复原", "检查是否有插件在 setup 里改写了 state.snapshot 的结构"),
    ("缺来源", "结局没有任何验证来源", "跑一遍 traverse 覆盖该结局，或用 --e2e 声明既有端到端用例"),
    ("无可用", "场景没有任何可走出边", "补 choices / goto，或把它声明为结局（无选项）"),
]


def _explain(message: str) -> tuple[str, str]:
    for keyword, meaning, fix in _RULES:
        if keyword in message:
            return meaning, fix
    return "门禁发现的未归类问题", "按报错位置定位；先跑 dse check / traverse 复现，再检查该场景的 goto/if/requires"


def _item(where: str, message: str, kind: str = "error") -> dict:
    meaning, fix = _explain(message)
    return {"where": where, "message": message, "meaning": meaning, "fix": fix, "kind": kind}


def collect(root: str | Path) -> list[dict]:
    """收集全部可解释问题（只读；装配失败也给出可读结论）。"""
    root = Path(root)
    try:
        project = load_project(root)
    except Exception as exc:  # noqa: BLE001 — 装配失败本身就是结论
        return [_item("工程", f"{type(exc).__name__}: {exc}")]

    items: list[dict] = []
    for error in validate_pack(project.dict, "工程"):
        items.append(_item("Schema", error.strip(" -")))
    for error in validate_scenes(project.dict, "工程"):
        items.append(_item("场景语义", error))
    for problem in find_dangling(project.dict):
        items.append(_item("内容", str(problem).strip(" -")))

    from ..cli import _assembly_problems
    from ..loader import load_yaml

    errors, _warnings = _assembly_problems(project, load_yaml(root / "dse.yml"))
    items.extend(_item("装配", error) for error in errors)

    from ..sdk import create_engine
    from ..traverse import coverage, traverse

    try:
        ctx = create_engine(root)
    except Exception as exc:  # noqa: BLE001
        # 装配失败时动态门禁无从谈起；结构性问题已收集，直接给结论
        items.append(_item("装配", f"引擎启动失败: {type(exc).__name__}: {exc}"))
        return _dedupe(items)
    try:
        trace = traverse(ctx, entry=ctx.services["engine"].entry)
        for error in trace.errors:
            items.append(_item(error.get("scene", "?"), error.get("error", "")))
        report = coverage(ctx.services["scenes"], trace)
        for ending in report.missing:
            items.append(_item(ending, "结局缺来源：没有任何路径可达，也未声明 --e2e"))
    finally:
        ctx.dispose()
    return _dedupe(items)


def _dedupe(items: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    result = []
    for item in items:
        key = (item["where"], item["message"])
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result
