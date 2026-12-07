"""DSEngine 插件内核 —— Cordis rc13 语义的 Python 原生实现（独立包）。

职责边界：本模块只依赖标准库，**不 import 任何 dse 概念**。
应用层（`dse_core`）通过 `dse_core.runtime` 兼容 shim 继续使用旧入口。

能力清单（P1 冻结口径，逐条对 CORDIS-RC13-MATRIX.md）：

- :class:`Service` —— 组件基类：``name`` / ``inject`` / ``config_schema``，
  ``setup()`` / ``async_setup()`` / ``dispose()`` / ``adispose()``。
- :class:`Context` —— 服务容器 + 事件总线：``use()``（``plugin()`` 兼容别名）、
  ``start()/astart()``、``dispose()/adispose()``、``isolate()``、``inspect()``、
  ``fiber()`` 控制面。
- :class:`Fiber` —— 单个组件的控制视图：``state`` / ``config`` / ``await_()`` /
  ``update()`` / ``restart()`` / ``dispose()``。

事件五模式：``emit``（观察）/ ``parallel``（容错扇出）/ ``serial``（遇错中断）/
``bail``（逆序委托）/ ``pipeline``（返回值链，``waterfall`` 为 rc13 别名）。
另有 ``dispatch_command`` 引擎命令拦截。

可逆副作用：``self.effect(fn, label=...)`` 立即执行 fn，其返回的 disposer
（callable 或 awaitable）随组件卸载**逆序**回滚；``self.on()`` 的监听器随
组件自动摘除；经 ``ctx.on()`` 无 owner 注册的监听器随所属 Context 回收。

异步语义（P1 引入）：``async_setup()`` / ``adispose()`` 由 ``astart()`` /
``adispose()`` await；异步 disposer 在 ``adispose()`` 中按逆序 await。
同步 ``dispose()`` 做最佳努力排空：无运行中事件循环时 ``asyncio.run``；
已在循环内则告警并要求改用 ``await ctx.adispose()``——不静默假装清理完成。

fiber 生命周期：PENDING → LOADING → ACTIVE / FAILED → UNLOADING → DISPOSED。
``update(config)`` / ``restart()`` / 单实例 ``dispose()`` **不级联**依赖者，
由 ``inspect()`` 暴露；级联卸载留 P5 多会话阶段（契约已写明）。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import random
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

__all__ = ["Context", "Fiber", "Service"]

_TERMINAL_STATES = frozenset({"ACTIVE", "FAILED", "DISPOSED"})


async def _await_value(value):
    """await 任意 awaitable 并返回值（供同步 effect 立即解析用）。"""
    return await value


class Service:
    """组件基类。子类声明 ``name`` 与 ``inject``，按需实现生命周期钩子。"""

    name: str = ""
    inject: tuple[str, ...] = ()
    config_schema: dict = {}  # {"required": [...], "properties": {k: {"type"/"enum"/"default"}}}

    def __init__(self, ctx: "Context", config: dict | None):
        self.ctx = ctx
        self.config = config or {}
        self._disposers: list = []
        self._effect_meta: list[dict] = []

    # ------------------------------------------------------------ 生命周期

    def setup(self) -> None:
        """依赖全部就绪后调用一次（同步阶段）。"""

    async def async_setup(self) -> None:
        """可选异步初始化；``Context.astart()`` 在 setup() 后按序 await。"""

    def dispose(self) -> None:
        """同步清理钩子（逆序）；disposer 栈由 Context 统一回滚。"""

    async def adispose(self) -> None:
        """可选异步清理钩子；``Context.adispose()`` 时 await。"""

    # ------------------------------------------------------------ 可逆副作用

    def effect(self, fn, label: str = "anonymous"):
        """Cordis ``ctx.effect`` 对应物：立即执行 fn，登记其返回的 disposer。

        - fn 返回 callable → 同步 disposer；
        - fn 返回 awaitable → 立即在无事件循环时解析（rc13：execute 立即执行），
          已有事件循环时登记为待解析项，``adispose()`` 时再解析；
        - 返回 falsy/非 callable → 只记录元数据，不登记 disposer。
        返回值照旧透传给调用方（通常是 disposer 本身）。
        """
        result = fn()
        if inspect.isawaitable(result):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                # 无事件循环：立即 await 拿到 disposer（rc13 语义：execute 立即执行）
                result = asyncio.run(_await_value(result))
            else:
                # 已在事件循环内：登记待解析项，adispose 时解析
                self._disposers.append(result)
                self._effect_meta.append({"label": label})
                return None
        if callable(result):
            self._disposers.append(result)
        self._effect_meta.append({"label": label})
        return result

    def on(self, event: str, handler):
        """``ctx.on`` 的 effect 版：监听器随本组件卸载自动摘除。"""
        return self.ctx.on(event, handler, owner=self)

    def get_effects(self) -> list[dict]:
        """effect 元数据诊断视图（label 列表；children 留空，rc13 树形留 P4）。"""
        return [{"label": item["label"], "children": []} for item in self._effect_meta]

    # ------------------------------------------------------------ disposer 回滚

    def _run_disposers(self) -> None:
        """同步逆序回滚全部 disposer；异步项在无事件循环时用 asyncio.run 排空。"""
        pending: list = []
        while self._disposers:
            item = self._disposers.pop()
            if inspect.isawaitable(item):
                pending.append(item)
                continue
            try:
                outcome = item()
                if inspect.isawaitable(outcome):
                    pending.append(outcome)
            except Exception as exc:  # noqa: BLE001
                self.ctx.warn(self.name, f"disposer 回滚失败: {exc}")
        if pending:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                try:
                    asyncio.run(self._drain_disposers(pending))
                except Exception as exc:  # noqa: BLE001
                    self.ctx.warn(self.name, f"异步 disposer 排空失败: {exc}")
            else:
                self.ctx.warn(
                    self.name,
                    "存在未等待的异步 disposer（当前处于事件循环内）；请改用 await ctx.adispose()",
                )

    async def _run_disposers_async(self) -> None:
        """异步逆序回滚全部 disposer；单个失败 warn 后继续。"""
        while self._disposers:
            item = self._disposers.pop()
            try:
                await self._ainvoke_disposer(item)
            except Exception as exc:  # noqa: BLE001
                self.ctx.warn(self.name, f"disposer 回滚失败: {exc}")

    async def _drain_disposers(self, items: list) -> None:
        for item in items:
            try:
                await self._ainvoke_disposer(item)
            except Exception as exc:  # noqa: BLE001
                self.ctx.warn(self.name, f"异步 disposer 排空失败: {exc}")

    @staticmethod
    async def _ainvoke_disposer(item) -> None:
        if inspect.isawaitable(item):
            item = await item
        if callable(item):
            outcome = item()
            if inspect.isawaitable(outcome):
                await outcome


class Fiber:
    """单个组件的控制视图（rc13 ``Fiber`` 的 Python 子集）。

    视图不复制状态：``state`` / ``config`` 实时读取所属 Context。
    ``update`` / ``restart`` / ``dispose`` **不级联**依赖者（见 CONTRACT §3）。
    """

    def __init__(self, ctx: "Context", name: str):
        if name not in ctx.fibers:
            raise AttributeError(name)
        self._ctx = ctx
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    @property
    def state(self) -> str:
        return self._ctx.fibers[self._name]["state"]

    @property
    def error(self) -> str | None:
        return self._ctx.fibers[self._name].get("error")

    @property
    def config(self) -> dict:
        service = self._ctx.services.get(self._name)
        return dict(getattr(service, "config", {}) or {})

    async def await_(self, timeout: float | None = None) -> "Fiber":
        """等到 ACTIVE / FAILED / DISPOSED（rc13 的 ``await()``；关键字避让）。"""
        started = time.monotonic()
        while self.state not in _TERMINAL_STATES:
            if timeout is not None and time.monotonic() - started > timeout:
                raise TimeoutError(f"fiber {self._name} 在 {timeout}s 内未收敛（state={self.state}）")
            await asyncio.sleep(0.005)
        return self

    async def update(self, config: dict) -> "Fiber":
        await self._ctx._areload(self._name, config)
        return self

    async def restart(self) -> "Fiber":
        await self._ctx._areload(self._name, self.config)
        return self

    async def dispose(self) -> None:
        await self._ctx._adispose_fiber(self._name)


class Context:
    """服务容器 + 配置 + 事件总线。"""

    def __init__(self, root: str | Path, quiet: bool = True, reactive: bool = False,
                 log_format: str = "text"):
        self.root = Path(root)
        self.quiet = quiet
        # P5：日志格式（text / json）；JSON 走 stderr，stdout 仍只放业务数据
        self.log_format = "json" if log_format == "json" else "text"
        # P5：事件命名空间隔离（默认共享总线；isolate(events=True) 显式开启）
        self._events_isolated = False
        # P5：事件追踪（默认关闭；enable_trace 可按事件名过滤 + 采样）
        self._trace_enabled = False
        self._trace_events: set[str] | None = None
        self._trace_sample = 1.0
        self._trace_rng = random.Random(0)
        self._trace: deque = deque(maxlen=2000)
        # P4 可选特性：依赖消失自动卸载、恢复自动重载。默认关闭，保持一次性装配的确定性。
        self.reactive = bool(reactive)
        self.services: dict[str, Service] = {}
        self._plugins: list[tuple[type[Service], dict]] = []
        self._classes: dict[str, type[Service]] = {}
        self._last_configs: dict[str, dict] = {}
        self._reactive_unloaded: list[tuple[str, dict]] = []
        self._listeners: dict[str, list] = {}
        self._setups: list[Service] = []
        self.fibers: dict[str, dict] = {}  # name -> {"state", "inject", "error"}
        # isolate：父上下文 + 本隔离域独立的服务名集合（None = 根域）
        self._parent: "Context | None" = None
        self._isolated: frozenset[str] = frozenset()
        self._children: list[Context] = []  # 隔离子域登记（层级制，inspect 聚合 + dispose 递归用）
        # 本上下文经手注册的监听器 [(event, handler, off)]——dispose 时按域回收无 owner 项
        self._own_listeners: list[tuple[str, object, "callable"]] = []

    # ------------------------------------------------------------ 隔离域

    def isolate(self, *service_names: str, events: bool = False) -> "Context":
        """创建一个服务隔离域（Cordis ``ctx.isolate`` 的 Python 原生对应物）。

        - 默认共享父域事件总线；``events=True`` 时该子域拥有独立事件命名空间
          （父域监听器收不到子域事件，反之亦然），已隔离的父域下新建子域默认继承隔离；
        - 列出的服务名在子域内独立注册（同名不同实例，互不干扰），未列出的沿父链解析。
        """
        child = Context(self.root, quiet=self.quiet, reactive=self.reactive,
                        log_format=self.log_format)
        child._parent = self
        child._isolated = frozenset(service_names)
        # 只有显式 events=True 才新开命名空间；嵌套子域默认加入最近的隔离祖先
        child._events_isolated = bool(events)
        child._trace_enabled = self._trace_enabled
        child._trace_events = self._trace_events
        child._trace_sample = self._trace_sample
        self._children.append(child)  # 层级登记：嵌套 isolate 的 realm 深度与递归 dispose 都依赖它
        return child

    @property
    def _bus(self) -> "Context":
        """事件总线所在域：最近的「显式隔离事件」祖先，否则根域。"""
        if self._events_isolated:
            return self
        ctx = self
        while ctx._parent is not None:
            ctx = ctx._parent
            if ctx._events_isolated:
                return ctx
        return ctx

    def _resolve_service(self, name: str):
        """服务解析：本地命中优先；隔离名单内的服务不向上穿透（响亮报错）。"""
        if name in self.services:
            return self.services[name]
        if self._parent is not None and name not in self._isolated:
            return self._parent._resolve_service(name)
        raise AttributeError(name)

    def _has_service(self, name: str) -> bool:
        """服务是否已就绪（本域或父链；隔离名单内的不向上穿透）。"""
        try:
            self._resolve_service(name)
            return True
        except AttributeError:
            return False

    # ------------------------------------------------------------ 注册与启动

    def use(self, cls: type[Service], config: dict | None = None) -> "Context":
        """登记一个组件（rc13 首选入口；``plugin()`` 为兼容别名）。"""
        return self.plugin(cls, config)

    def plugin(self, cls: type[Service], config: dict | None = None) -> "Context":
        """登记一个组件（setup 前的声明阶段）。"""
        if not cls.name:
            raise ValueError(f"插件 {cls.__name__} 未声明 name")
        self._plugins.append((cls, config or {}))
        return self

    def start(self) -> "Context":
        """按 inject 依赖拓扑排序，依次实例化并 setup（全程维护 fiber 状态）。"""
        names = [cls.name for cls, _cfg in self._plugins]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"插件名称重复: {duplicates}（同名组件必须唯一）")
        declared = {cls.name: (cls, cfg) for cls, cfg in self._plugins}
        self._classes = {name: cls for name, (cls, _cfg) in declared.items()}
        self.fibers = {
            name: {"state": "PENDING", "inject": list(cls.inject), "error": None}
            for name, (cls, _cfg) in declared.items()
        }
        done: set[str] = set()
        while len(done) < len(declared):
            ready = [
                name for name in declared
                if name not in done and all(
                    dep in done or (dep not in declared and self._has_service(dep))
                    for dep in declared[name][0].inject
                )
            ]
            if not ready:
                remaining = sorted(set(declared) - done)
                raise RuntimeError(f"插件依赖存在循环或引用了未注册的服务: {remaining}")
            for name in ready:
                cls, cfg = declared[name]
                fiber = self.fibers[name]
                fiber["state"] = "LOADING"
                try:
                    merged = self._validate_config(cls, cfg)
                    instance = cls(self, merged)
                    self.services[name] = instance
                    self._setups.append(instance)
                    self._last_configs[name] = merged
                    instance.setup()
                except Exception as exc:
                    fiber["state"] = "FAILED"
                    fiber["error"] = f"{type(exc).__name__}: {exc}"
                    raise
                fiber["state"] = "ACTIVE"
                done.add(name)
        return self

    async def astart(self) -> "Context":
        """``start()`` 后按序 await 各组件 ``async_setup()``（P1 引入）。"""
        self.start()
        for instance in list(self._setups):
            fiber = self.fibers.get(instance.name)
            try:
                await instance.async_setup()
            except Exception as exc:
                if fiber is not None:
                    fiber["state"] = "FAILED"
                    fiber["error"] = f"{type(exc).__name__}: {exc}"
                raise
        return self

    # ------------------------------------------------------------ 卸载

    def dispose(self) -> None:
        """同步卸载全部组件 + 子域递归 + 监听器按域回收（幂等）。

        异步 disposer 与 ``adispose()`` 钩子做最佳努力排空（无事件循环时
        ``asyncio.run``）；已在事件循环内则告警，调用方应改用 ``await adispose()``。
        """
        for instance in reversed(self._setups):
            self._dispose_instance_sync(instance)
        self._setups.clear()
        self.services.clear()
        self._reactive_unloaded.clear()
        for child in reversed(list(self._children)):
            child.dispose()
        for _event, _handler, off in self._own_listeners:
            try:
                off()
            except Exception as exc:  # noqa: BLE001
                self.warn("dispose", f"监听器摘除失败: {exc}")
        self._own_listeners.clear()
        if self._bus is self:
            for event_name in self._listeners:
                self._listeners[event_name] = []
        if self._parent is not None and self in self._parent._children:
            self._parent._children.remove(self)

    async def adispose(self) -> None:
        """可等待的完整卸载：异步 disposer / ``adispose()`` 钩子全部 await（P1 引入）。"""
        for instance in reversed(self._setups):
            await self._dispose_instance_async(instance)
        self._setups.clear()
        self.services.clear()
        self._reactive_unloaded.clear()
        for child in reversed(list(self._children)):
            await child.adispose()
        for _event, _handler, off in self._own_listeners:
            try:
                off()
            except Exception as exc:  # noqa: BLE001
                self.warn("adispose", f"监听器摘除失败: {exc}")
        self._own_listeners.clear()
        if self._bus is self:
            for event_name in self._listeners:
                self._listeners[event_name] = []
        if self._parent is not None and self in self._parent._children:
            self._parent._children.remove(self)

    def dispose_fiber(self, name: str) -> None:
        """单实例提前终止（同步；不级联依赖者）。"""
        instance = self.services.pop(name, None)
        if instance is None:
            return
        fiber = self.fibers.setdefault(
            name, {"state": "PENDING", "inject": list(getattr(instance, "inject", ())), "error": None}
        )
        fiber["state"] = "UNLOADING"
        try:
            instance.dispose()
        except Exception as exc:  # noqa: BLE001
            self.warn(name, f"dispose 失败: {exc}")
        instance._run_disposers()
        if type(instance).adispose is not Service.adispose:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                try:
                    asyncio.run(instance.adispose())
                except Exception as exc:  # noqa: BLE001
                    self.warn(name, f"adispose 失败: {exc}")
            else:
                self.warn(name, "异步 adispose 未等待；请改用 await ctx.fiber(name).dispose()")
        if instance in self._setups:
            self._setups.remove(instance)
        fiber["state"] = "DISPOSED"
        self._warn_active_dependents(name)

    async def _adispose_fiber(self, name: str) -> None:
        instance = self.services.pop(name, None)
        if instance is None:
            return
        fiber = self.fibers.setdefault(
            name, {"state": "PENDING", "inject": list(getattr(instance, "inject", ())), "error": None}
        )
        fiber["state"] = "UNLOADING"
        try:
            instance.dispose()
        except Exception as exc:  # noqa: BLE001
            self.warn(name, f"dispose 失败: {exc}")
        try:
            await instance.adispose()
        except Exception as exc:  # noqa: BLE001
            self.warn(name, f"adispose 失败: {exc}")
        await instance._run_disposers_async()
        if instance in self._setups:
            self._setups.remove(instance)
        fiber["state"] = "DISPOSED"
        self._warn_active_dependents(name)

    def uninstall_fiber(self, name: str) -> None:
        """P4 可选 reactive：卸载组件；reactive=True 时级联卸载依赖它的组件。

        默认（reactive=False）与 ``dispose_fiber`` 完全一致，不改变一次性装配语义。
        """
        instance = self.services.get(name)
        if instance is not None:
            self._last_configs[name] = dict(instance.config or {})
        if not self.reactive:
            self.dispose_fiber(name)
            return
        victims = self._dependents_of(name)
        for victim in reversed(victims):  # 先卸叶子，再卸中间层
            self._reactive_unloaded.append((victim.name, dict(victim.config or {})))
            self.dispose_fiber(victim.name)
        self.dispose_fiber(name)  # 依赖者全部退场后再卸被依赖者，避免中间态告警

    def _dependents_of(self, removed: str) -> list[Service]:
        """按依赖闭包求「会因 removed 消失而失效」的 ACTIVE 组件（不含 removed 自身）。"""
        unavailable = {removed}
        victims: list[Service] = []
        changed = True
        while changed:
            changed = False
            for instance in list(self._setups):
                if instance.name in unavailable:
                    continue
                if any(dep in unavailable for dep in getattr(type(instance), "inject", ())):
                    victims.append(instance)
                    unavailable.add(instance.name)
                    changed = True
        return victims

    def reinstall_fiber(self, name: str) -> None:
        """P4 可选 reactive：恢复组件，并按依赖序恢复因它而自动卸载的组件。"""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(self.areinstall_fiber(name))
            return
        raise RuntimeError("已在事件循环内：请改用 await ctx.areinstall_fiber(name)")

    async def areinstall_fiber(self, name: str) -> None:
        if name not in self._classes:
            raise AttributeError(name)
        await self._areload(name, self._last_configs.get(name, {}))
        pending = list(reversed(self._reactive_unloaded))
        for dep_name, config in pending:
            await self._areload(dep_name, config)
        self._reactive_unloaded.clear()

    def fiber(self, name: str) -> Fiber:
        """fiber 控制面视图（未注册抛 AttributeError）。"""
        return Fiber(self, name)

    async def _areload(self, name: str, config: dict) -> None:
        """单实例热重建：校验 → 卸载 → 以新配置重建（不级联依赖者）。"""
        cls = self._classes.get(name)
        if cls is None:
            raise AttributeError(name)
        merged = self._validate_config(cls, config or {})
        old = self.services.get(name)
        index = self._setups.index(old) if old in self._setups else len(self._setups)
        await self._adispose_fiber(name)
        fiber = self.fibers.setdefault(
            name, {"state": "PENDING", "inject": list(cls.inject), "error": None}
        )
        fiber["state"] = "LOADING"
        fiber["error"] = None
        try:
            instance = cls(self, merged)
            self.services[name] = instance
            self._setups.insert(index, instance)
            self._last_configs[name] = merged
            instance.setup()
            await instance.async_setup()
        except Exception as exc:
            fiber["state"] = "FAILED"
            fiber["error"] = f"{type(exc).__name__}: {exc}"
            raise
        fiber["state"] = "ACTIVE"

    def _dispose_instance_sync(self, instance: Service) -> None:
        fiber = self.fibers.get(instance.name)
        if fiber is not None:
            fiber["state"] = "UNLOADING"
        try:
            instance.dispose()
        except Exception as exc:  # noqa: BLE001 — 清理失败不阻断退出流程
            self.warn(instance.name, f"dispose 失败: {exc}")
        instance._run_disposers()
        if type(instance).adispose is not Service.adispose:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                try:
                    asyncio.run(instance.adispose())
                except Exception as exc:  # noqa: BLE001
                    self.warn(instance.name, f"adispose 失败: {exc}")
            else:
                self.warn(instance.name, "异步 adispose 未等待；请改用 await ctx.adispose()")
        if fiber is not None:
            fiber["state"] = "DISPOSED"

    async def _dispose_instance_async(self, instance: Service) -> None:
        fiber = self.fibers.get(instance.name)
        if fiber is not None:
            fiber["state"] = "UNLOADING"
        try:
            instance.dispose()
        except Exception as exc:  # noqa: BLE001
            self.warn(instance.name, f"dispose 失败: {exc}")
        try:
            await instance.adispose()
        except Exception as exc:  # noqa: BLE001
            self.warn(instance.name, f"adispose 失败: {exc}")
        await instance._run_disposers_async()
        if fiber is not None:
            fiber["state"] = "DISPOSED"

    def _warn_active_dependents(self, name: str) -> None:
        for other in self._setups:
            if other.name == name:
                continue
            if name in getattr(type(other), "inject", ()):
                self.warn(other.name, f"依赖的服务 {name} 已单独卸载，本实例仍为 ACTIVE（不级联）")

    # ------------------------------------------------------------ 巡检

    def inspect(self) -> list[dict]:
        """全部 fiber 的快照（name / state / inject / error），供巡检与 doctor。

        根域调用时递归聚合隔离子域的 fiber（子域条目标注 realm 深度）。
        """
        snap = [{"name": name, **fiber} for name, fiber in self.fibers.items()]
        for child in self._children:
            for entry in child.inspect():
                snap.append({**entry, "realm": entry.get("realm", 0) + 1})
        return snap

    # ------------------------------------------------------------ 配置校验

    @staticmethod
    def _validate_config(cls: type[Service], config: dict) -> dict:
        """按组件声明的 config_schema 校验配置；缺 required / 型错响亮报错，
        default 自动填充。schema 是 JSON Schema 的最小实用子集，零依赖。"""
        schema = cls.config_schema
        if not schema:
            return config
        merged = dict(config)
        props = schema.get("properties", {})
        for key, rule in props.items():
            if key not in merged and "default" in rule:
                merged[key] = rule["default"]
        for key in schema.get("required", []):
            if key not in merged:
                raise ValueError(f"插件 {cls.name} 缺少必需配置项: {key}")
        type_map = {
            "str": str, "int": int, "float": (int, float), "bool": bool,
            "list": list, "dict": dict,
        }
        for key, rule in props.items():
            if key not in merged:
                continue
            value = merged[key]
            if "type" in rule and not isinstance(value, type_map[rule["type"]]):
                raise ValueError(
                    f"插件 {cls.name} 配置项 {key} 类型应为 {rule['type']}，"
                    f"实际 {type(value).__name__}: {value!r}"
                )
            if "enum" in rule and value not in rule["enum"]:
                raise ValueError(
                    f"插件 {cls.name} 配置项 {key} 取值须为 {rule['enum']} 之一，"
                    f"实际: {value!r}"
                )
        return merged

    # ------------------------------------------------------------ 事件

    def on(self, event: str, handler, owner: Service | None = None):
        """注册监听器，返回 off 函数；指定 owner 时监听器随该组件卸载自动摘除。"""
        bus = self._bus
        bus._listeners.setdefault(event, []).append(handler)

        def off() -> None:
            handlers = bus._listeners.get(event, [])
            if handler in handlers:
                handlers.remove(handler)

        if owner is not None:
            owner._disposers.append(off)
        self._own_listeners.append((event, handler, off))
        return off

    def once(self, event: str, handler, owner: Service | None = None):
        """一次性监听（rc13 ``ctx.once`` 对应物，P1 引入）。"""
        holder: list = []

        def wrapper(*args):
            for off in holder:
                off()
            return handler(*args)

        off = self.on(event, wrapper, owner=owner)
        holder.append(off)
        return off

    def emit(self, event: str, *args) -> None:
        self._trace_event("emit", event, len(self._bus._listeners.get(event, [])))
        for handler in list(self._bus._listeners.get(event, [])):
            handler(*args)

    def parallel(self, event: str, *args) -> list:
        """并行扇出：容错收集全部监听器结果，单个失败 warn 后继续。"""
        self._trace_event("parallel", event, len(self._bus._listeners.get(event, [])))
        results = []
        for handler in list(self._bus._listeners.get(event, [])):
            try:
                results.append(handler(*args))
            except Exception as exc:  # noqa: BLE001 — 扇出语义：单个失败不拖垮全局
                self.warn("parallel", f"监听器 {handler!r} 失败: {exc}")
                results.append(None)
        return results

    def serial(self, event: str, *args) -> list:
        """串行链：按注册序收集结果，任一监听器抛错即停并上抛（中间件语义）。"""
        self._trace_event("serial", event, len(self._bus._listeners.get(event, [])))
        results = []
        for handler in list(self._bus._listeners.get(event, [])):
            results.append(handler(*args))
        return results

    def bail(self, event: str, *args):
        """逆注册序，首个非 None/False 返回即停（scene/mode 委托）。"""
        self._trace_event("bail", event, len(self._bus._listeners.get(event, [])))
        for handler in reversed(self._bus._listeners.get(event, [])):
            result = handler(*args)
            if result is not None and result is not False:
                return result
        return None

    def pipeline(self, event: str, value, *args):
        """顺序变换（text/render）：每个监听器接收当前值并返回新值。"""
        self._trace_event("pipeline", event, len(self._bus._listeners.get(event, [])))
        for handler in self._bus._listeners.get(event, []):
            value = handler(value, *args)
        return value

    def waterfall(self, event: str, value, *args):
        """``pipeline`` 的 rc13 别名（P1 引入）。"""
        return self.pipeline(event, value, *args)

    def dispatch_command(self, line: str, choices: list):
        """引擎命令分发：逆注册序拦截；返回 None = 无人处理，回落默认命令。"""
        self._trace_event("command", "engine/command", len(self._bus._listeners.get("engine/command", [])))
        for handler in reversed(self._bus._listeners.get("engine/command", [])):
            result = handler(line, choices)
            if result is not None:
                return result
        return None

    # ------------------------------------------------------------ 追踪（P5）

    def enable_trace(self, events: list[str] | None = None, sample: float = 1.0) -> None:
        """开启事件追踪；events 为事件名白名单（None = 全部），sample 为采样率 0..1。"""
        self._trace_enabled = True
        self._trace_events = set(events) if events else None
        self._trace_sample = max(0.0, min(1.0, float(sample)))

    def disable_trace(self) -> None:
        self._trace_enabled = False

    def trace_records(self) -> list[dict]:
        return list(self._trace)

    def _trace_event(self, kind: str, event: str, listeners: int = 0) -> None:
        if not self._trace_enabled:
            return
        if self._trace_events is not None and event not in self._trace_events:
            return
        if self._trace_sample < 1.0 and self._trace_rng.random() > self._trace_sample:
            return
        self._trace.append({
            "seq": len(self._trace) + 1,
            "kind": kind,
            "event": event,
            "listeners": listeners,
            "ts": time.time(),
        })

    # ------------------------------------------------------------ 日志

    def log(self, level: str, service: str, message: str) -> None:
        if self.quiet and level == "info":
            return
        if self.log_format == "json":
            payload = {
                "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "level": level,
                "service": service,
                "message": message,
            }
            print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
            return
        print(f"[{level}] [{service}] {message}", file=sys.stderr)

    def info(self, service: str, message: str) -> None:
        self.log("info", service, message)

    def warn(self, service: str, message: str) -> None:
        self.log("warn", service, message)

    def error(self, service: str, message: str) -> None:
        self.log("error", service, message)

    # ------------------------------------------------------------ 便捷访问

    def __getattr__(self, name: str) -> Service:
        # ctx.state / ctx.io / ctx.engine —— 与 Node 版一致的写法
        try:
            return self._resolve_service(name)
        except AttributeError:
            raise AttributeError(name) from None
