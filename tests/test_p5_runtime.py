"""P5 工程级运行时：多会话隔离 / 事件命名空间 / GC / 结构化日志 / 追踪 / 大工程基线。"""

from __future__ import annotations

import json
import threading

import pytest
import yaml

from dse_core import sdk
from dse_core.cli import main
from dse_core.traverse import traverse
from dse_engine import Context, Service


class Counter(Service):
    name = "counter"

    def __init__(self, ctx, config):
        super().__init__(ctx, config)
        self.count = 0


# ------------------------------------------------------------ 多会话并发

def test_ten_sessions_are_isolated(tmp_path):
    root = Context(root=tmp_path)
    root.use(Counter).start()
    sessions = [root.isolate("counter", events=True) for _ in range(10)]
    for session in sessions:
        session.use(Counter).start()

    barrier = threading.Barrier(10)

    def worker(session):
        barrier.wait()
        for _ in range(100):
            session.services["counter"].count += 1

    threads = [threading.Thread(target=worker, args=(s,)) for s in sessions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert [s.services["counter"].count for s in sessions] == [100] * 10
    assert root.services["counter"].count == 0  # 根域不被子域污染
    root.dispose()


def test_sessions_keep_own_event_namespace(tmp_path):
    root = Context(root=tmp_path)
    seen_root: list[str] = []
    root.on("evt", lambda: seen_root.append("root"))
    session = root.isolate(events=True)
    seen_session: list[str] = []
    session.on("evt", lambda: seen_session.append("session"))

    root.emit("evt")
    session.emit("evt")
    assert seen_root == ["root"]
    assert seen_session == ["session"]


def test_default_isolate_shares_bus(tmp_path):
    root = Context(root=tmp_path)
    seen: list[str] = []
    root.on("evt", lambda: seen.append("root"))
    session = root.isolate("counter")
    session.emit("evt")
    assert seen == ["root"]


def test_nested_isolate_inherits_event_isolation(tmp_path):
    root = Context(root=tmp_path)
    parent = root.isolate(events=True)
    child = parent.isolate()
    seen: list[str] = []
    root.on("evt", lambda: seen.append("root"))
    child.emit("evt")
    assert seen == []
    assert child._bus is parent


def test_isolated_bus_cleared_on_child_dispose(tmp_path):
    root = Context(root=tmp_path)
    session = root.isolate(events=True)
    session.on("evt", lambda: None)
    assert len(session._listeners["evt"]) == 1
    session.dispose()
    assert session._listeners["evt"] == []
    assert root._children == []


def test_hundred_cycles_no_listener_residue(tmp_path):
    root = Context(root=tmp_path)
    root.on("root-evt", lambda: None)
    for _ in range(100):
        session = root.isolate("counter", events=True)
        session.use(Counter).start()
        session.on("session-evt", lambda: None)
        session.dispose()
        assert session._listeners.get("session-evt") == []
    assert root._listeners["root-evt"]  # 根域监听器仍存活
    assert root._children == []
    root.dispose()
    assert root._listeners["root-evt"] == []


# ------------------------------------------------------------ 结构化日志 / 追踪

def test_json_log_format(tmp_path, capsys):
    ctx = Context(root=tmp_path, quiet=False, log_format="json")
    ctx.warn("svc", "注意")
    line = capsys.readouterr().err.strip()
    payload = json.loads(line)
    assert payload["level"] == "warn"
    assert payload["service"] == "svc"
    assert payload["message"] == "注意"
    assert "ts" in payload
    ctx.dispose()


def test_trace_records_selected_events(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.enable_trace(events=["a"], sample=1.0)
    ctx.on("a", lambda value=None: value)
    ctx.on("b", lambda: None)
    ctx.emit("a")
    ctx.emit("b")
    ctx.pipeline("a", "x")
    records = ctx.trace_records()
    assert {r["event"] for r in records} == {"a"}
    assert {r["kind"] for r in records} == {"emit", "pipeline"}
    ctx.disable_trace()
    ctx.emit("a")
    assert len(ctx.trace_records()) == len(records)
    ctx.dispose()


def test_trace_sample_zero_disables(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.enable_trace(sample=0.0)
    ctx.on("a", lambda: None)
    ctx.emit("a")
    assert ctx.trace_records() == []
    ctx.dispose()


def test_trace_command_dispatch(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.enable_trace()
    ctx.on("engine/command", lambda line, choices: None)
    ctx.dispatch_command("x", [])
    assert ctx.trace_records()[0]["kind"] == "command"
    ctx.dispose()


# ------------------------------------------------------------ 依赖顺序压测

def test_real_state_service_sessions_are_isolated(tmp_path):
    from dse_core.plugins.state import StateService

    root = Context(root=tmp_path)
    sessions = [root.isolate("state", events=True) for _ in range(5)]
    for i, session in enumerate(sessions):
        session.use(StateService, {"initial": {"who": i}}).start()
    for i, session in enumerate(sessions):
        session.services["state"].set("who", i * 10)
    assert [s.services["state"].get("who") for s in sessions] == [0, 10, 20, 30, 40]
    root.dispose()


def test_session_dispose_is_idempotent(tmp_path):
    root = Context(root=tmp_path)
    session = root.isolate(events=True)
    session.use(Counter).start()
    session.dispose()
    session.dispose()
    assert root._children == []


def test_inspect_marks_session_realm_depth(tmp_path):
    root = Context(root=tmp_path)
    sessions = [root.isolate("counter") for _ in range(3)]
    for session in sessions:
        session.use(Counter).start()
    realms = [item.get("realm") for item in root.inspect() if item.get("realm")]
    assert realms == [1, 1, 1]
    root.dispose()


def test_child_context_is_collectable_after_dispose(tmp_path):
    import gc
    import weakref

    root = Context(root=tmp_path)
    session = root.isolate(events=True)
    session.on("evt", lambda: None)
    ref = weakref.ref(session)
    session.dispose()
    del session
    gc.collect()
    assert ref() is None
    root.dispose()


def test_isolated_sessions_do_not_see_each_other(tmp_path):
    root = Context(root=tmp_path)
    seen: list[str] = []
    a = root.isolate(events=True)
    b = root.isolate(events=True)
    a.on("evt", lambda: seen.append("a"))
    b.emit("evt")
    assert seen == []
    root.dispose()


def test_trace_ring_buffer_is_bounded(tmp_path):
    ctx = Context(root=tmp_path)
    ctx.enable_trace()
    ctx.on("e", lambda: None)
    for _ in range(2100):
        ctx.emit("e")
    assert len(ctx.trace_records()) == 2000
    ctx.dispose()


def test_json_log_suppresses_info_when_quiet(tmp_path, capsys):
    ctx = Context(root=tmp_path, quiet=True, log_format="json")
    ctx.info("svc", "被静默")
    assert capsys.readouterr().err == ""
    ctx.dispose()


def test_thousand_scene_check_via_cli(tmp_path, capsys):
    scenes = {}
    for i in range(1000):
        scene_id = f"n{i}"
        scenes[scene_id] = (
            {"text": "终"}
            if i == 999
            else {"text": f"第 {i} 步", "choices": [{"text": "继续", "goto": f"n{i + 1}"}]}
        )
    pack = {"pack": {"id": "big", "name": "big", "version": "0.1.0", "entry": "n0"}, "scenes": scenes}
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "big.yml").write_text(yaml.safe_dump(pack, allow_unicode=True), encoding="utf-8")
    (tmp_path / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/big.yml]\n- id: state\n- id: io\n- id: engine\n",
        encoding="utf-8",
    )
    assert main(["check", "--root", str(tmp_path)]) == 0
    assert "1000" in capsys.readouterr().out


def test_dependency_dispose_order_stress(tmp_path):
    log: list[str] = []

    class S(Service):
        name = "s0"

        def setup(self):
            log.append("+" + self.name)

        def dispose(self):
            log.append("-" + self.name)

    classes = [S]
    for i in range(1, 10):
        classes.append(type(f"S{i}", (Service,), {
            "name": f"s{i}",
            "inject": (f"s{i - 1}",),
            "setup": lambda self: log.append("+" + self.name),
            "dispose": lambda self: log.append("-" + self.name),
        }))

    for _ in range(50):
        log.clear()
        ctx = Context(root=tmp_path)
        for cls in classes:
            ctx.use(cls)
        ctx.start()
        ctx.dispose()
        assert log[0] == "+s0" and log[-1] == "-s0"
        assert log[-2] == "-s1"


# ------------------------------------------------------------ 1000 场景基线

def test_thousand_scene_traverse_no_false_truncation(tmp_path):
    scenes = {}
    for i in range(1000):
        scene_id = f"n{i}"
        if i == 999:
            scenes[scene_id] = {"text": "终"}
        else:
            scenes[scene_id] = {
                "text": f"第 {i} 步",
                "choices": [{"text": "继续", "goto": f"n{i + 1}"}],
            }
    pack = {"pack": {"id": "big", "name": "big", "version": "0.1.0", "entry": "n0"}, "scenes": scenes}
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "big.yml").write_text(yaml.safe_dump(pack, allow_unicode=True), encoding="utf-8")
    (tmp_path / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/big.yml]\n- id: state\n- id: io\n- id: engine\n",
        encoding="utf-8",
    )
    ctx = sdk.create_engine(tmp_path)
    try:
        trace = traverse(ctx, entry="n0")
        assert len(trace.visited) == 1000
        assert trace.truncated == []
        assert trace.errors == []
    finally:
        ctx.dispose()
