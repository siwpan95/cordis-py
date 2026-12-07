"""引擎 SDK —— 编程式入口（宿主程序 / 测试 / 工具链用）。

移植自 dse-core(Node) sdk/index.js。SDK 不改变引擎行为，只是把装配 /
字典 / 图分析 / 注册表收成一个门面::

    from dse_core import create_engine, play, inspect_project

    ctx = create_engine(root="./my-game")   # 装配插件，不进入主循环
    ctx.engine.run()                        # 需要时自行驱动
    ctx.state.get("gold")

    play(root="./my-game")                  # 装配并跑完整局（CLI 用）
    inspect_project("./my-game")            # 只读体检（不启动引擎）
"""

from __future__ import annotations

import importlib
from importlib import metadata
from pathlib import Path

from . import graph, loader, manifest, modes
from .loader import load_project
from .plugins.achievements import AchievementsService
from .plugins.ai_narrator import AiNarratorService
from .plugins.combat import CombatService
from .plugins.console_io import ConsoleIO
from .plugins.dialogue import DialogueService
from .plugins.diary import DiaryService
from .plugins.engine import EngineService
from .plugins.hot_reload import HotReloadService
from .plugins.i18n import I18nService
from .plugins.save import SaveService
from .plugins.save_migrate import SaveMigrateService
from .plugins.scenes import SceneService
from .plugins.sound import SoundService
from .plugins.state import StateService
from .plugins.telemetry import TelemetryService
from .plugins.trade import TradeService
from .runtime import Context, Service

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "ENTRY_GROUP",
    "analyze",
    "create_engine",
    "inspect_project",
    "list_entry_point_plugins",
    "load_dict",
    "load_packs",
    "load_project",
    "play",
    "scene_chars",
    "Context",
    "Service",
    "graph",
    "loader",
    "manifest",
    "modes",
]

# 内置插件表：dse.yml 里写 id 即可；第三方插件写「模块.类名」全路径
# 内核层：scenes / state / io / engine
# 能力层：combat / trade / diary / dialogue（各接管一种 scene.mode）
# 系统层：save / save-migrate / achievements / i18n
# 表现层：sound    开发层：hot-reload
_BUILTIN_PLUGINS = {
    "scenes": SceneService,
    "state": StateService,
    "io": ConsoleIO,
    "engine": EngineService,
    "combat": CombatService,
    "trade": TradeService,
    "diary": DiaryService,
    "dialogue": DialogueService,
    "save": SaveService,
    "save-migrate": SaveMigrateService,
    "achievements": AchievementsService,
    "i18n": I18nService,
    "sound": SoundService,
    "hot-reload": HotReloadService,
    "telemetry": TelemetryService,
    "ai-narrator": AiNarratorService,
}


def engine_root() -> Path:
    """引擎自带示例工程目录（随包发布：dse.yml + content/，pip 安装后即可玩）。"""
    return Path(__file__).resolve().parent / "example"


ENTRY_GROUP = "dse_core.plugins"  # 第三方插件发行物的 entry point 组（P2）


def _entry_point_map() -> dict[str, object]:
    """当前环境已安装的 entry point 插件（name → EntryPoint）。

    `importlib.metadata` 在 3.10 前后返回类型不同：统一用 select()（有则用），
    否则回落 dict 取法；任何异常都按"没有 entry point"处理，不影响内置插件。
    """
    try:
        eps = metadata.entry_points()
        selected = eps.select(group=ENTRY_GROUP) if hasattr(eps, "select") else eps.get(ENTRY_GROUP, [])
        return {ep.name: ep for ep in selected}
    except Exception:  # noqa: BLE001 — 元数据损坏不应拖垮引擎装配
        return {}


def list_entry_point_plugins() -> list[dict]:
    """已安装的 entry point 插件清单（doctor / 文档用，含加载失败信息）。"""
    result = []
    for name, ep in sorted(_entry_point_map().items()):
        entry = {"name": name, "value": getattr(ep, "value", "")}
        try:
            ep.load()
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {exc}"
        result.append(entry)
    return result


def _resolve_plugin(name: str) -> type[Service]:
    if name in _BUILTIN_PLUGINS:
        return _BUILTIN_PLUGINS[name]
    entry_points = _entry_point_map()
    if name in entry_points:
        cls = entry_points[name].load()
        if not (isinstance(cls, type) and issubclass(cls, Service)):
            raise TypeError(f"entry point 插件 {name} 不是 Service 的子类")
        return cls
    if "." in name:
        module_path, _, cls_name = name.rpartition(".")
        module = importlib.import_module(module_path)
        cls = getattr(module, cls_name)
        if not (isinstance(cls, type) and issubclass(cls, Service)):
            raise TypeError(f"{name} 不是 dse_core.runtime.Service 的子类")
        return cls
    raise ValueError(
        f"未知插件: {name}（内置: {sorted(_BUILTIN_PLUGINS)}；"
        f"第三方用「模块.类名」或 entry point 组 {ENTRY_GROUP}）"
    )


def create_engine(root: str | Path | None = None, *, entry: str | None = None,
                  quiet: bool = True) -> Context:
    """装配引擎（加载 dse.yml 声明的全部插件并 setup），不进入主循环。"""
    root = Path(root) if root else engine_root()
    ctx = Context(root=root, quiet=quiet)
    project = loader.load_yaml(root / "dse.yml")
    if not isinstance(project, list):
        raise ValueError(f"{root / 'dse.yml'} 必须是插件条目列表")
    for item in project:
        if not isinstance(item, dict) or not item.get("id"):
            raise ValueError(f"dse.yml 插件条目缺少 id: {item!r}")
        config = item.get("config")
        if entry and item["id"] == "engine":
            # 0.7.0：--entry 直接注入 engine config，不再写 os.environ。
            # 旧实现把 DSE_ENTRY 写进进程环境且从不清理，同一进程里先按章起步
            # 做 fuzz、再跑 e2e 回放时，后者的入口会被上一次带偏（实战踩坑）。
            # 外部显式设置的 DSE_ENTRY 仍按 engine.py 的既有优先级生效。
            config = {**(config or {}), "entry": str(entry)}
        cls = _resolve_plugin(item.get("name") or item["id"])
        try:
            Context._validate_config(cls, config or {})
        except ValueError as exc:
            line = loader.locate_manifest_entry(root / "dse.yml", item["id"])
            where = f"{root / 'dse.yml'}:{line}" if line else str(root / "dse.yml")
            raise ValueError(f"{where}: 插件 {item['id']} 配置错误: {exc}") from exc
        ctx.plugin(cls, config)
    ctx.start()
    return ctx


def assert_entry(ctx, entry: str | None = None, label: str | None = None) -> None:
    """P4：开局前校验入口场景（附相近候选）。只在实际游玩路径调用，不改装配层。"""
    import difflib

    scenes = ctx.services.get("scenes")
    engine = ctx.services.get("engine")
    if scenes is None:
        return
    target = str(entry) if entry else str(getattr(engine, "entry", ""))
    if target and not scenes.has(target):
        where = label or ("--entry" if entry else "engine.entry")
        close = difflib.get_close_matches(target, list(scenes.ids), n=3)
        hint = f"；相近: {', '.join(close)}" if close else ""
        raise ValueError(f"入口场景不存在（{where}）: {target}{hint}")


def play(root: str | Path | None = None, *, entry: str | None = None,
         quiet: bool = True) -> int:
    """装配并跑完整局（阻塞到退出/结局），返回进程退出码。"""
    ctx = create_engine(root, entry=entry, quiet=quiet)
    try:
        assert_entry(ctx, entry)
        engine = ctx.services["engine"]
        engine.start()
        return engine.exit_code
    except Exception:
        ctx.dispose()
        raise


def load_dict(root: str | Path | None = None) -> dict:
    """离线加载场景字典（CLI 只读命令用，不进主循环、不占 stdin）。"""
    root = Path(root) if root else engine_root()
    project = load_project(root)
    return {
        "root": root,
        "dict": project.dict,
        "ids": project.ids,
        "packFiles": project.pack_files,
        "entry": project.entry,
    }


def load_packs(root: str | Path | None = None) -> list[dict]:
    """列出全部内容包的规范化 manifest（dse packs 用，P2 完整 CLI）。"""
    root = Path(root) if root else engine_root()
    return load_project(root).manifests


def inspect_project(root: str | Path | None = None) -> dict:
    """只读地分析一个内容项目（不启动引擎、不占 stdin）。"""
    root = Path(root) if root else engine_root()
    project = load_project(root)
    report = graph.analyze(project.dict, project.entry)
    return {
        "root": str(root),
        "entry": project.entry,
        "packFiles": project.pack_files,
        "packs": project.manifests,
        "scenes": len(project.ids),
        "endings": len(report["endings"]),
        "endingsReachable": len(report["endingsReachable"]),
        "unreachable": report["unreachable"],
        "dangling": report["dangling"],
    }


# 与 Node 版 SDK 同名的导出
analyze = graph.analyze
scene_chars = loader.scene_chars
