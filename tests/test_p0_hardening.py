"""P0 地基加固回归测试（盘点 A/B 类欠账的钉子）。

对应修复：
- B1 loader 路径白名单上移 + --allow-external-packs 逃生口（含 _cmd_saves 同口径）
- B2 save 对 achievements 软依赖（仅启用 save 的工程必须能启动）
- B3 表达式资源上限（挡 9**9**9 / 深度 / 节点 / 大字面量 / 字面量取属性）
- B5 dispose 按域回收无 owner 监听器 + 隔离子域递归卸载 + DSE_INPUT 清理
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from dse_core import create_engine
from dse_core.loader import load_project
from dse_core.runtime import Context, Service
from dse_core.safety import UnsafeExpression, evaluate


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """防止 CLI 直写的进程环境变量泄漏进其他用例。"""
    monkeypatch.delenv("DSE_ALLOW_EXTERNAL_PACKS", raising=False)
    monkeypatch.delenv("DSE_INPUT", raising=False)
    yield
    os.environ.pop("DSE_ALLOW_EXTERNAL_PACKS", None)
    os.environ.pop("DSE_INPUT", None)


# ------------------------------------------------------------ 工程夹具

_MIN_PACK = """pack: { id: t, name: 测试包, version: 0.1.0, entry: start }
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

_MIN_DSE_YML = """- id: scenes
  config:
    packs:
      - ./content/pack.yml
- id: state
  config:
    initial: { gold: 0 }
- id: io
- id: engine
- id: save
"""


def _make_project(tmp_path: Path, dse_yml: str) -> Path:
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(dse_yml, encoding="utf-8")
    (proj / "content" / "pack.yml").write_text(_MIN_PACK, encoding="utf-8")
    return proj


# ------------------------------------------------------------ B1 路径白名单

def test_loader_rejects_pack_outside_project(tmp_path):
    """构造 packs: ../outside.yml —— load_project 必须拒绝（实测出的越界缺口）。"""
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "outside.yml").write_text(_MIN_PACK, encoding="utf-8")
    proj = _make_project(tmp_path, _MIN_DSE_YML.replace("./content/pack.yml", "../outside/outside.yml"))

    with pytest.raises(ValueError, match="越出工程目录"):
        load_project(proj)


def test_loader_allows_external_pack_via_flag(tmp_path):
    """显式逃生口：allow_external_packs=True 放行（外部共享包是合法用法）。"""
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "outside.yml").write_text(_MIN_PACK, encoding="utf-8")
    proj = _make_project(tmp_path, _MIN_DSE_YML.replace("./content/pack.yml", "../outside/outside.yml"))

    project = load_project(proj, allow_external_packs=True)
    assert set(project.ids) == {"start", "end"}


def test_loader_allows_external_pack_via_env(tmp_path, monkeypatch):
    """环境变量逃生口与参数等价。"""
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "outside.yml").write_text(_MIN_PACK, encoding="utf-8")
    proj = _make_project(tmp_path, _MIN_DSE_YML.replace("./content/pack.yml", "../outside/outside.yml"))

    monkeypatch.setenv("DSE_ALLOW_EXTERNAL_PACKS", "1")
    project = load_project(proj)
    assert set(project.ids) == {"start", "end"}


def test_cmd_saves_rejects_dir_outside_project(tmp_path):
    """_cmd_saves 与 loader 同口径：存档目录越界退出码 1。"""
    from dse_core.cli import main

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "dse.yml").write_text(
        "- id: save\n  config:\n    dir: ../outside-saves\n", encoding="utf-8"
    )
    assert main(["saves", "--root", str(proj)]) == 1


def test_cmd_saves_allows_dir_outside_with_global_flag(tmp_path):
    """全局 --allow-external-packs 逃生口对 saves 生效（目录不存在→友好提示→0）。"""
    from dse_core.cli import main

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "dse.yml").write_text(
        "- id: save\n  config:\n    dir: ../outside-saves\n", encoding="utf-8"
    )
    assert main(["--allow-external-packs", "saves", "--root", str(proj)]) == 0


# ------------------------------------------------------------ B2 save 软依赖

def test_save_only_project_starts_and_saves(tmp_path):
    """仅启用 save（不启用 achievements）的工程必须能启动（盘点实测的启动失败）。"""
    proj = _make_project(tmp_path, _MIN_DSE_YML)
    os.environ["DSE_INPUT"] = "1"  # ConsoleIO 在构造时读取，须先于 create_engine
    try:
        ctx = create_engine(proj)
    finally:
        os.environ.pop("DSE_INPUT", None)
    assert ctx.save is not None  # 装配即通过（原缺陷在拓扑排序期就崩）

    # 不进主循环（quit 路径会 dispose 整个 ctx），直接用 goto 驱动到结局再存取
    ctx.engine.goto("end")
    assert ctx.engine.current == "end"

    ctx.save.save("auto")
    record = json.loads((ctx.save.dir / "auto.json").read_text(encoding="utf-8"))
    assert "achievements" not in record  # 未启用成就插件 → 不写成就字段

    ctx.engine.goto("start")
    assert ctx.save.load("auto") is True
    assert ctx.engine.current == "end"
    ctx.dispose()


def test_save_with_achievements_still_persists(tmp_path):
    """软依赖不回归：同时启用 achievements 时成就仍随档。"""
    os.environ["DSE_INPUT"] = "1"
    try:
        ctx = create_engine(_make_project(tmp_path, _MIN_DSE_YML + "- id: achievements\n"))
    finally:
        os.environ.pop("DSE_INPUT", None)
    ctx.engine.goto("end")
    ctx.save.save("auto")
    record = json.loads((ctx.save.dir / "auto.json").read_text(encoding="utf-8"))
    assert record["achievements"] == []
    ctx.dispose()


# ------------------------------------------------------------ B3 表达式上限

def test_pow_bomb_rejected_fast():
    """9**9**9 必须被快速拒绝，而不是吃满 CPU（盘点 B3 的核心场景）。"""
    start = time.perf_counter()
    with pytest.raises(UnsafeExpression):
        evaluate("9**9**9", {})
    assert time.perf_counter() - start < 1.0


def test_reasonable_pow_still_works():
    """正常幂运算不受影响（含右结合链）。"""
    assert evaluate("2**10", {}) == 1024
    assert evaluate("2**2**3", {}) == 256  # 2**(2**3)


def test_chained_pow_result_cap():
    """链式幂每层结果封顶：(9**9)**9 允许（约 258 位），再往上顶掉。"""
    assert evaluate("(9**9)**9", {}) == (9 ** 9) ** 9
    with pytest.raises(UnsafeExpression):
        evaluate("(9**(9**9))**9", {})  # 内层 9**(9**9) 的指数 3.87 亿 → 拒绝
    with pytest.raises(UnsafeExpression):
        evaluate("(((9**9)**9)**9)**9", {})  # 结果位长约 2 万 > 4096 → 拒绝


def test_huge_integer_literal_rejected():
    with pytest.raises(UnsafeExpression):
        evaluate("gold >= 9223372036854775808", {"gold": 0})


def test_literal_attribute_access_rejected():
    """'x'.upper 返回方法对象会被 bool() 判真——必须拒绝字面量取属性。"""
    with pytest.raises(UnsafeExpression):
        evaluate("'x'.upper", {})
    with pytest.raises(UnsafeExpression):
        evaluate("[1, 2].pop", {})
    # 命名空间链不受影响
    assert evaluate("items.sword >= 1", {"items": {"sword": 2}}) is True


def test_node_and_depth_caps():
    with pytest.raises(UnsafeExpression):
        evaluate("1+" * 400 + "1", {})      # 节点数超限
    with pytest.raises(UnsafeExpression):
        evaluate("not " * 30 + "True", {})  # 嵌套深度超限


# ------------------------------------------------------------ B5 生命周期

def test_dispose_removes_ownerless_listeners():
    """无 owner 监听器随 dispose 回收（宿主多会话不再残留）。"""
    ctx = Context(root=".")
    ctx.on("evt", lambda: None)
    assert len(ctx._listeners["evt"]) == 1
    ctx.dispose()
    assert ctx._listeners["evt"] == []


def test_root_dispose_recursively_disposes_children():
    """根域 dispose 递归卸载隔离子域，子域从登记表摘除。"""
    class Counter(Service):
        name = "counter"

    root = Context(root=".")
    child = root.isolate()
    child.plugin(Counter)
    child.start()
    assert child.fibers["counter"]["state"] == "ACTIVE"

    root.dispose()
    assert child.fibers["counter"]["state"] == "DISPOSED"
    assert root._children == []


def test_child_dispose_keeps_root_bus():
    """子域 dispose 只回收自己经手的监听器，不动根域总线。"""
    root = Context(root=".")
    root.on("evt", lambda: None)  # 根域无 owner 监听器

    class Counter(Service):
        name = "counter"

    child = root.isolate()
    child.plugin(Counter)
    child.start()
    child.on("evt2", lambda: None)  # 经子域注册 → 落在共享总线上

    child.dispose()
    assert len(root._listeners["evt"]) == 1    # 根域的监听器不受影响
    assert root._listeners["evt2"] == []       # 子域经手的被回收
    assert child.fibers["counter"]["state"] == "DISPOSED"
    assert root._children == []                # 子域自我摘除
    root.dispose()


def test_nested_isolate_realm_depth():
    """嵌套 isolate 的 realm 深度按层级累计（修复原扁平登记下的深度算错）。"""
    class Counter(Service):
        name = "counter"
        def __init__(self, ctx, config):
            super().__init__(ctx, config)
            self.count = 0

    root = Context(root=".")
    child = root.isolate("counter")
    grand = child.isolate("counter")
    child.plugin(Counter)
    child.start()
    grand.plugin(Counter)
    grand.start()

    realms = sorted(e["realm"] for e in root.inspect() if e.get("realm"))
    assert realms == [1, 2]
    root.dispose()


# ------------------------------------------------------------ B5 DSE_INPUT 清理

def test_cmd_play_cleans_dse_input():
    """dse play --input 结束后不残留 DSE_INPUT（与 dse test 同口径）。"""
    from dse_core.cli import main

    assert main(["play", "--input", "2"]) == 0
    assert os.environ.get("DSE_INPUT") is None
