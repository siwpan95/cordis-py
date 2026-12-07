"""P4 对齐上游：reactive 装配 / inspect 机读 / 错误定位 / entry 校验 / 矩阵一致性。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from dse_core import sdk
from dse_core.cli import main
from dse_core.loader import load_yaml
from dse_engine import Context, Service

_BASE = """- id: scenes
  config:
    packs: [./content/p.yml]
- id: state
- id: io
- id: engine
"""

_PACK = """pack: { id: t, name: t, version: 0.1.0, entry: start }
scenes:
  start:
    text: 开始
    choices:
      - { text: 走, goto: end }
  end:
    text: 完
    choices:
      - { text: 再来, goto: '@restart' }
"""


def _project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(_BASE, encoding="utf-8")
    (proj / "content" / "p.yml").write_text(_PACK, encoding="utf-8")
    return proj


# ------------------------------------------------------------ reactive（默认关闭）

class A(Service):
    name = "a"


class B(Service):
    name = "b"
    inject = ("a",)


class C(Service):
    name = "c"
    inject = ("b",)


def test_reactive_cascade_is_opt_in(tmp_path):
    ctx = Context(root=tmp_path)  # 默认 reactive=False
    ctx.use(A).use(B).use(C).start()
    ctx.uninstall_fiber("a")
    assert "a" not in ctx.services
    assert ctx.fibers["b"]["state"] == "ACTIVE"  # 默认不级联
    assert ctx.fibers["c"]["state"] == "ACTIVE"
    ctx.dispose()


def test_reactive_uninstall_cascades_transitively(tmp_path):
    ctx = Context(root=tmp_path, reactive=True)
    ctx.use(A).use(B).use(C).start()
    ctx.uninstall_fiber("a")
    assert set(ctx.services) == set()
    for name in ("a", "b", "c"):
        assert ctx.fibers[name]["state"] == "DISPOSED"


def test_reactive_reinstall_restores_dependency_order(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            log.append(self.name)

        def dispose(self):
            log.append("off:" + self.name)

    class Q(P):
        name = "q"
        inject = ("p",)

    class R(P):
        name = "r"
        inject = ("q",)

    ctx = Context(root=tmp_path, reactive=True)
    ctx.use(P).use(Q).use(R).start()
    log.clear()
    ctx.uninstall_fiber("p")
    assert log == ["off:r", "off:q", "off:p"]  # 先卸叶子，最后卸被依赖者
    ctx.reinstall_fiber("p")
    assert log[-3:] == ["p", "q", "r"]
    assert all(ctx.fibers[n]["state"] == "ACTIVE" for n in ("p", "q", "r"))
    ctx.dispose()


def test_reactive_reinstall_preserves_config(tmp_path):
    class P(Service):
        name = "p"
        config_schema = {"properties": {"level": {"type": "int", "default": 1}}}

    class Q(Service):
        name = "q"
        inject = ("p",)

    ctx = Context(root=tmp_path, reactive=True)
    ctx.use(P, {"level": 7}).use(Q).start()
    ctx.uninstall_fiber("p")
    ctx.reinstall_fiber("p")
    assert ctx.services["p"].config["level"] == 7
    assert ctx.fibers["q"]["state"] == "ACTIVE"
    ctx.dispose()


def test_reactive_async_reinstall(tmp_path):
    ctx = Context(root=tmp_path, reactive=True)
    ctx.use(A).use(B).start()
    ctx.uninstall_fiber("a")

    async def restore():
        await ctx.areinstall_fiber("a")

    asyncio.run(restore())
    assert ctx.fibers["a"]["state"] == "ACTIVE"
    assert ctx.fibers["b"]["state"] == "ACTIVE"
    ctx.dispose()


def test_reactive_reinstall_unknown_is_noop():
    ctx = Context(root=".")
    with pytest.raises(AttributeError):
        ctx.reinstall_fiber("nope")
    ctx.dispose()


def test_dispose_clears_reactive_state(tmp_path):
    ctx = Context(root=tmp_path, reactive=True)
    ctx.use(A).use(B).start()
    ctx.uninstall_fiber("a")
    assert ctx._reactive_unloaded
    ctx.dispose()
    assert ctx._reactive_unloaded == []


# ------------------------------------------------------------ inspect / doctor live

def test_inspect_json_is_machine_readable(tmp_path, capsys):
    proj = _project(tmp_path)
    assert main(["inspect", "--root", str(proj), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    fibers = {item["name"]: item for item in payload["fibers"]}
    assert fibers["scenes"]["state"] == "ACTIVE"
    assert fibers["engine"]["inject"] == ["scenes", "state", "io"]


def test_doctor_live_shows_fiber_states(tmp_path, capsys):
    proj = _project(tmp_path)
    assert main(["doctor", "--root", str(proj), "--live"]) == 0
    out = capsys.readouterr().out
    assert "实时 fiber 状态" in out
    assert "scenes" in out and "ACTIVE" in out


def test_ctx_inspect_entries_have_contract_keys(tmp_path):
    proj = _project(tmp_path)
    ctx = sdk.create_engine(proj)
    try:
        for item in ctx.inspect():
            assert {"name", "state", "inject", "error"} <= set(item)
    finally:
        ctx.dispose()


# ------------------------------------------------------------ 错误定位 / entry 校验

def test_yaml_error_has_line_and_column(tmp_path):
    path = tmp_path / "bad.yml"
    path.write_text("a: [1, 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.yml:\d+:\d+"):
        load_yaml(path)


def test_plugin_config_error_has_manifest_line(tmp_path):
    proj = _project(tmp_path)
    text = (proj / "dse.yml").read_text(encoding="utf-8").replace("- id: engine", "- id: engine\n  config:\n    maxHistory: many")
    (proj / "dse.yml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=r"dse\.yml:\d+.*maxHistory"):
        sdk.create_engine(proj)


def test_assert_entry_suggests_close_matches(tmp_path):
    proj = _project(tmp_path)
    ctx = sdk.create_engine(proj)
    try:
        with pytest.raises(ValueError, match="相近"):
            sdk.assert_entry(ctx, "star")
    finally:
        ctx.dispose()


def test_play_rejects_bad_entry_before_running(tmp_path):
    proj = _project(tmp_path)
    with pytest.raises(ValueError, match="入口场景不存在"):
        sdk.play(proj, entry="nope")


def test_engine_entry_validated(tmp_path):
    proj = _project(tmp_path)
    text = (proj / "dse.yml").read_text(encoding="utf-8").replace("- id: engine", "- id: engine\n  config:\n    entry: missing")
    (proj / "dse.yml").write_text(text, encoding="utf-8")
    ctx = sdk.create_engine(proj)
    try:
        with pytest.raises(ValueError, match="engine.entry"):
            sdk.assert_entry(ctx)
    finally:
        ctx.dispose()


# ------------------------------------------------------------ 回归与矩阵一致性

def test_dispose_order_is_reverse_of_setup(tmp_path):
    log: list[str] = []

    class P(Service):
        name = "p"

        def setup(self):
            log.append("setup:" + self.name)

        def dispose(self):
            log.append("dispose:" + self.name)

    class Q(P):
        name = "q"
        inject = ("p",)

    ctx = Context(root=tmp_path).use(P).use(Q).start()
    ctx.dispose()
    assert log == ["setup:p", "setup:q", "dispose:q", "dispose:p"]


def test_example_project_still_starts_without_changes():
    ctx = sdk.create_engine(sdk.engine_root())
    try:
        assert ctx.fibers["engine"]["state"] == "ACTIVE"
    finally:
        ctx.dispose()


def test_matrix_has_code_mapping_and_upgrade_flow():
    text = (Path(__file__).resolve().parents[1] / "CORDIS-RC13-MATRIX.md").read_text(encoding="utf-8")
    assert "## 8. P1/P4 引入项的代码与回归映射" in text
    assert "## 9. 上游升级吸收流程" in text
    assert "test_engine_kernel" in text and "test_p4_alignment" in text
