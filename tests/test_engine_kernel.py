"""DSEngine 内核独立测试（P1）：只 import `dse_engine`，不依赖任何 dse 概念。

覆盖：注册/拓扑/配置校验/fiber 状态机/事件五模式/effect（含异步）/
isolate 隔离域/单实例与递归卸载/100 次启停无残留。
异步用例统一用 asyncio.run 驱动（不引入 pytest-asyncio）。
"""

from __future__ import annotations

import asyncio

import pytest

from dse_engine import Context, Fiber, Service


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------ 注册与拓扑

def test_service_requires_name(tmp_path):
    class NoName(Service):
        pass

    with pytest.raises(ValueError, match="未声明 name"):
        Context(root=tmp_path).use(NoName)


def test_use_alias_registers(tmp_path):
    class P(Service):
        name = "p"

    ctx = Context(root=tmp_path).use(P)
    assert ctx.start().services["p"].name == "p"
    ctx.dispose()


def test_duplicate_names_rejected(tmp_path):
    class P(Service):
        name = "p"

    ctx = Context(root=tmp_path).use(P).use(P)
    with pytest.raises(ValueError, match="插件名称重复"):
        ctx.start()


def test_topological_order(tmp_path):
    order: list[str] = []

    class A(Service):
        name = "a"

        def setup(self):
            order.append("a")

    class B(Service):
        name = "b"
        inject = ("a",)

        def setup(self):
            order.append("b")

    ctx = Context(root=tmp_path).use(B).use(A).start()
    assert order == ["a", "b"]
    ctx.dispose()


def test_unknown_dependency_raises(tmp_path):
    class P(Service):
        name = "p"
        inject = ("missing",)

    with pytest.raises(RuntimeError, match="未注册的服务"):
        Context(root=tmp_path).use(P).start()


def test_dependency_cycle_raises(tmp_path):
    class A(Service):
        name = "a"
        inject = ("b",)

    class B(Service):
        name = "b"
        inject = ("a",)

    with pytest.raises(RuntimeError, match="循环"):
        Context(root=tmp_path).use(A).use(B).start()


def test_setup_failure_marks_failed(tmp_path):
    class Bad(Service):
        name = "bad"

        def setup(self):
            raise RuntimeError("boom")

    ctx = Context(root=tmp_path).use(Bad)
    with pytest.raises(RuntimeError, match="boom"):
        ctx.start()
    assert ctx.fibers["bad"]["state"] == "FAILED"
    assert "boom" in ctx.fibers["bad"]["error"]


def test_fiber_states_happy_path(tmp_path):
    class P(Service):
        name = "p"

    ctx = Context(root=tmp_path).use(P).start()
    assert ctx.fibers["p"]["state"] == "ACTIVE"
    assert ctx.inspect()[0]["name"] == "p"
    assert ctx.fiber("p").state == "ACTIVE"
    assert isinstance(ctx.fiber("p"), Fiber)
    ctx.dispose()
    assert ctx.fibers["p"]["state"] == "DISPOSED"


# ------------------------------------------------------------ effect 与事件

def test_effect_disposers_reverse_order(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            self.effect(lambda: lambda: log.append("first-off"))
            self.effect(lambda: lambda: log.append("second-off"))

    ctx = Context(root=tmp_path).use(P).start()
    ctx.dispose()
    assert log == ["second-off", "first-off"]


def test_effect_failure_warns_and_continues(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            self.effect(lambda: lambda: log.append("ok"))
            self.effect(lambda: _boom)

    def _boom():
        raise RuntimeError("boom")

    ctx = Context(root=tmp_path).use(P).start()
    ctx.dispose()
    assert log == ["ok"]


def test_effect_metadata_labels(tmp_path):
    class P(Service):
        name = "p"

        def setup(self):
            self.effect(lambda: lambda: None, label="conn")
            self.effect(lambda: lambda: None, label="timer")

    ctx = Context(root=tmp_path).use(P).start()
    labels = [item["label"] for item in ctx.services["p"].get_effects()]
    assert labels == ["conn", "timer"]
    ctx.dispose()


def test_async_disposer_awaited_in_adispose(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            async def disposer():
                log.append("async-off")

            self.effect(lambda: disposer)

    ctx = Context(root=tmp_path).use(P).start()
    run(ctx.adispose())
    assert log == ["async-off"]


def test_sync_dispose_best_effort_drains_async_disposer(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            async def disposer():
                log.append("drained")

            self.effect(lambda: disposer)

    ctx = Context(root=tmp_path).use(P).start()
    ctx.dispose()  # 无事件循环 → asyncio.run 排空
    assert log == ["drained"]


def test_owner_listener_removed_on_dispose(tmp_path):
    class P(Service):
        name = "p"

        def setup(self):
            self.on("evt", lambda: None)

    ctx = Context(root=tmp_path).use(P).start()
    assert len(ctx._listeners["evt"]) == 1
    ctx.dispose()
    assert ctx._listeners["evt"] == []


def test_ownerless_listener_removed_on_dispose(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.on("evt", lambda: None)
    ctx.dispose()
    assert ctx._listeners["evt"] == []


def test_once_listener_fires_once(tmp_path):
    calls: list[int] = []
    ctx = Context(root=tmp_path)
    ctx.once("evt", lambda: calls.append(1))
    ctx.emit("evt")
    ctx.emit("evt")
    assert calls == [1]
    ctx.dispose()


def test_waterfall_alias_equals_pipeline(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.on("text", lambda value: value + "b")
    ctx.on("text", lambda value: value + "c")
    assert ctx.waterfall("text", "a") == "abc"
    assert ctx.pipeline("text", "a") == "abc"
    ctx.dispose()


def test_five_dispatch_modes(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.on("e", lambda: "x")
    assert ctx.emit("e") is None
    assert ctx.parallel("e") == ["x"]
    assert ctx.serial("e") == ["x"]
    assert ctx.bail("e") == "x"
    ctx.dispose()


# ------------------------------------------------------------ 配置校验

def test_config_defaults_and_types(tmp_path):
    class P(Service):
        name = "p"
        config_schema = {"properties": {"level": {"type": "int", "default": 1}}}

    ctx = Context(root=tmp_path).use(P).start()
    assert ctx.services["p"].config["level"] == 1
    ctx.dispose()


def test_config_required(tmp_path):
    class P(Service):
        name = "p"
        config_schema = {"required": ["token"]}

    with pytest.raises(ValueError, match="缺少必需配置项"):
        Context(root=tmp_path).use(P).start()


def test_config_type_error(tmp_path):
    class P(Service):
        name = "p"
        config_schema = {"properties": {"level": {"type": "int"}}}

    with pytest.raises(ValueError, match="类型应为 int"):
        Context(root=tmp_path).use(P, {"level": "high"}).start()


def test_config_enum_error(tmp_path):
    class P(Service):
        name = "p"
        config_schema = {"properties": {"mode": {"enum": ["a", "b"]}}}

    with pytest.raises(ValueError, match="取值须为"):
        Context(root=tmp_path).use(P, {"mode": "c"}).start()


# ------------------------------------------------------------ 生命周期

def test_dispose_idempotent(tmp_path):
    class P(Service):
        name = "p"

    ctx = Context(root=tmp_path).use(P).start()
    ctx.dispose()
    ctx.dispose()  # 不炸即通过
    assert ctx.services == {}


def test_astart_runs_async_setup(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            log.append("setup")

        async def async_setup(self):
            log.append("async-setup")

    ctx = Context(root=tmp_path).use(P)
    run(ctx.astart())
    assert log == ["setup", "async-setup"]
    assert ctx.fiber("p").state == "ACTIVE"
    run(ctx.adispose())


def test_astart_failure_marks_failed(tmp_path):
    class P(Service):
        name = "p"

        async def async_setup(self):
            raise RuntimeError("async boom")

    ctx = Context(root=tmp_path).use(P)
    with pytest.raises(RuntimeError, match="async boom"):
        run(ctx.astart())
    assert ctx.fibers["p"]["state"] == "FAILED"


def test_fiber_await_returns_active(tmp_path):
    class P(Service):
        name = "p"

    ctx = Context(root=tmp_path).use(P).start()
    fiber = run(ctx.fiber("p").await_(timeout=1))
    assert fiber.state == "ACTIVE"
    ctx.dispose()


def test_fiber_update_applies_new_config(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"
        config_schema = {"properties": {"level": {"type": "int", "default": 1}}}

        def setup(self):
            self.effect(lambda: lambda: log.append("old-off"))

    ctx = Context(root=tmp_path).use(P, {"level": 1}).start()
    run(ctx.fiber("p").update({"level": 2}))
    assert ctx.services["p"].config["level"] == 2
    assert ctx.fiber("p").state == "ACTIVE"
    assert log == ["old-off"]
    ctx.dispose()


def test_fiber_restart_keeps_active(tmp_path):
    class P(Service):
        name = "p"

    ctx = Context(root=tmp_path).use(P).start()
    old = ctx.services["p"]
    run(ctx.fiber("p").restart())
    assert ctx.services["p"] is not old
    assert ctx.fiber("p").state == "ACTIVE"
    ctx.dispose()


def test_fiber_dispose_single_instance(tmp_path, capsys):
    class A(Service):
        name = "a"

    class B(Service):
        name = "b"
        inject = ("a",)

    ctx = Context(root=tmp_path).use(A).use(B).start()
    run(ctx.fiber("a").dispose())
    assert "a" not in ctx.services
    assert ctx.fibers["a"]["state"] == "DISPOSED"
    assert ctx.fibers["b"]["state"] == "ACTIVE"  # 不级联
    assert "不级联" in capsys.readouterr().err
    ctx.dispose()


# ------------------------------------------------------------ isolate

def test_isolate_independent_instances(tmp_path):
    class Counter(Service):
        name = "counter"

        def __init__(self, ctx, config):
            super().__init__(ctx, config)
            self.count = 0

    root = Context(root=tmp_path)
    child = root.isolate("counter")
    root.use(Counter).start()
    child.use(Counter).start()
    root.services["counter"].count = 1
    assert child.services["counter"].count == 0
    root.dispose()


def test_isolate_nonpenetration(tmp_path):
    class Counter(Service):
        name = "counter"

    root = Context(root=tmp_path)
    child = root.isolate("counter")
    root.use(Counter).start()
    with pytest.raises(AttributeError):
        _ = child.counter  # 隔离名单内不向上穿透
    root.dispose()


def test_isolate_fallthrough_and_shared_bus(tmp_path):
    seen: list[int] = []

    class Counter(Service):
        name = "counter"

    root = Context(root=tmp_path)
    root.use(Counter).start()
    child = root.isolate("other")  # counter 不在隔离名单 → 沿父链解析
    assert child.counter is root.services["counter"]
    root.on("evt", lambda: seen.append(1))
    child.emit("evt")  # 共享总线
    assert seen == [1]
    root.dispose()


def test_nested_realm_depth(tmp_path):
    class Counter(Service):
        name = "counter"

    root = Context(root=tmp_path)
    child = root.isolate("counter")
    grand = child.isolate("counter")
    child.use(Counter).start()
    grand.use(Counter).start()
    realms = sorted(e["realm"] for e in root.inspect() if e.get("realm"))
    assert realms == [1, 2]
    root.dispose()


def test_root_dispose_recurses_children(tmp_path):
    class Counter(Service):
        name = "counter"

    root = Context(root=tmp_path)
    child = root.isolate()
    child.use(Counter).start()
    root.dispose()
    assert child.fibers["counter"]["state"] == "DISPOSED"
    assert root._children == []


def test_child_dispose_keeps_root_bus(tmp_path):
    root = Context(root=tmp_path)
    root.on("evt", lambda: None)
    child = root.isolate()

    class Counter(Service):
        name = "counter"

    child.use(Counter).start()
    child.on("evt2", lambda: None)
    child.dispose()
    assert len(root._listeners["evt"]) == 1
    assert root._listeners["evt2"] == []
    root.dispose()


# ------------------------------------------------------------ 压测

def test_hundred_start_stop_no_residue(tmp_path):
    class A(Service):
        name = "a"

    class B(Service):
        name = "b"
        inject = ("a",)

    for _ in range(100):
        ctx = Context(root=tmp_path).use(A).use(B).start()
        ctx.on("tick", lambda: None)
        assert ctx.fiber("b").state == "ACTIVE"
        ctx.dispose()
        assert ctx.services == {}
        assert ctx._setups == []
        assert ctx._listeners["tick"] == []
        assert ctx._children == []


def test_async_cycles_no_residue(tmp_path):
    class A(Service):
        name = "a"

        async def async_setup(self):
            return None

        def setup(self):
            async def disposer():
                return None

            self.effect(lambda: disposer)

    for _ in range(20):
        ctx = Context(root=tmp_path).use(A)
        run(ctx.astart())
        run(ctx.adispose())
        assert ctx.services == {}
        assert ctx._setups == []
