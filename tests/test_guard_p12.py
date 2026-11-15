"""P12（0.7.0）：数值护栏 / 失败分支 / 随机源隔离 / 入口隔离 / 阅读版出口。

需求来源是 ``skyrim-lifeline`` 的实战校验：109 场景的八条通关路径全部以
``hp=-38 / soul=-22 / trust=129 / warmth≈5`` 抵达结局（数值不参与判定），
战斗随机不受 ``engine.seed`` 控制，``create_engine(entry=)`` 污染进程环境，
且 ``export-html`` 在 12 个非 normal 场景硬中断。本文件把这些坑固化成回归。
"""

import json
import os
import random
import re
from pathlib import Path

from dse_core import create_engine, play
from dse_core.export_html import (
    find_unsupported,
    mode_reading_exits,
    render_html,
)
from dse_core.plugins.state import StateService
from dse_core.runtime import Context

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _state(config):
    return StateService(Context(root=".", quiet=True), config)


# --------------------------------------------------------------- state.bounds

def test_bounds_clamps_apply_and_reports_final_to():
    state = _state({
        "initial": {"hp": 20, "trust": 40, "soul": 10},
        "bounds": {"hp": {"min": 0, "max": 20},
                   "trust": {"min": 0, "max": 100},
                   "soul": {"min": 0, "max": 10}},
    })
    changes = state.apply({"hp": -58, "trust": +90, "soul": -32})
    assert state.get("hp") == 0
    assert state.get("trust") == 100
    assert state.get("soul") == 0
    # 变更记录里 to 必须是钳制后的值，不能留下「-38」这种假中间态
    assert {c["path"]: c["to"] for c in changes} == {"hp": 0, "trust": 100, "soul": 0}


def test_bounds_short_form_and_max_reference():
    state = _state({
        "initial": {"hp": 20, "maxHp": 20, "trust": 40},
        "bounds": {"hp": {"min": 0, "max": "maxHp"}, "trust": 100},
    })
    state.apply({"maxHp": +10, "hp": +30, "trust": +200})
    assert state.get("hp") == 30          # 上限跟随 maxHp=30
    assert state.get("trust") == 100      # 简写等价于 {max: 100}
    state.apply({"maxHp": -20})
    assert state.get("hp") == 10          # 上限回落时 clamp_all 把 hp 拉回来


def test_bounds_applies_to_restore_and_reset():
    state = _state({
        "initial": {"hp": 20},
        "bounds": {"hp": {"min": 0, "max": 20}},
    })
    state.restore({"hp": -999})
    assert state.get("hp") == 0
    state.apply({"hp": +999})
    assert state.get("hp") == 20
    state.reset()
    assert state.get("hp") == 20


def test_bounds_emits_clamp_event():
    ctx = Context(root=".", quiet=True)
    seen = []
    ctx.on("state/clamped", lambda path, old, new: seen.append((path, old, new)))
    state = StateService(ctx, {"initial": {"hp": 20}, "bounds": {"hp": {"min": 0}}})
    state.apply({"hp": -25})
    assert seen == [("hp", -5, 0)]        # 钳制前值 -5 → 钳制后 0
    assert state.get("hp") == 0


def test_no_bounds_is_backward_compatible():
    state = _state({"initial": {"hp": 20, "gold": 5}})
    changes = state.apply({"hp": -5, "gold": +1})
    assert state.get("hp") == 15
    assert changes[0] == {"path": "hp", "from": 20, "to": 15}


# ---------------------------------------------------------------- state.fatal

def test_fatal_target_respects_order_and_no_match():
    state = _state({
        "initial": {"hp": 10, "warmth": 50},
        "fatal": [{"when": "warmth <= 0", "goto": "end-frozen"},
                  {"when": "hp <= 0", "goto": "end-dead"}],
    })
    assert state.fatal_target() is None
    state.apply({"warmth": -100, "hp": -100})
    assert state.fatal_target() == "end-frozen"   # 声明顺序优先
    state.apply({"warmth": +51})    # -50 + 51 = 1 > 0，warmth 规则解除
    assert state.fatal_target() == "end-dead"


def test_fatal_redirects_before_entering_next_scene(tmp_path, monkeypatch, capsys):
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "c.yml").write_text(
        "pack: { id: c, name: c, version: 0.1.0, entry: start }\n"
        "scenes:\n"
        "  start:\n"
        "    title: 起点\n"
        "    text: 起点\n"
        "    choices:\n"
        "      - { text: 受伤, do: { hp: -10 }, goto: next }\n"
        "  next:\n"
        "    title: 继续\n"
        "    text: 不该看到这段\n"
        "  dead:\n"
        "    title: 死亡\n"
        "    text: 你倒下了。\n",
        encoding="utf-8",
    )
    (tmp_path / "dse.yml").write_text(
        "- id: scenes\n  config: { packs: [./content/c.yml] }\n"
        "- id: state\n  config:\n"
        "    initial: { hp: 10 }\n"
        "    bounds: { hp: { min: 0, max: 20 } }\n"
        "    fatal: [ { when: 'hp <= 0', goto: dead } ]\n"
        "- id: io\n"
        "- id: engine\n  config: { entry: start, prompt: '> ' }\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DSE_INPUT", "1")
    assert play(root=str(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "你倒下了。" in out
    assert "不该看到这段" not in out


def test_fatal_checks_after_on_enter_not_only_on_transition(tmp_path, monkeypatch, capsys):
    """onEnter 扣血致死：必须在渲染/结局判定前改道，不能先显示致命场景文本。"""
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "c.yml").write_text(
        "pack: { id: c, name: c, version: 0.1.0, entry: start }\n"
        "scenes:\n"
        "  start:\n"
        "    title: 起点\n"
        "    text: 起点\n"
        "    choices:\n"
        "      - { text: 走进风雪, goto: cold }\n"
        "  cold:\n"
        "    title: 风雪\n"
        "    text: 不该看到这段\n"
        "    onEnter: { hp: -10 }\n"          # 进入即扣光血
        "    choices:\n"
        "      - { text: 继续, goto: safe }\n"
        "  safe:\n"
        "    title: 安全\n"
        "    text: 你安全了\n"
        "  dead:\n"
        "    title: 死亡\n"
        "    text: 你冻死了。\n",
        encoding="utf-8",
    )
    (tmp_path / "dse.yml").write_text(
        "- id: scenes\n  config: { packs: [./content/c.yml] }\n"
        "- id: state\n  config:\n"
        "    initial: { hp: 10 }\n"
        "    bounds: { hp: { min: 0, max: 10 } }\n"
        "    fatal: [ { when: 'hp <= 0', goto: dead } ]\n"
        "- id: io\n"
        "- id: engine\n  config: { entry: start, prompt: '> ' }\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DSE_INPUT", "1,1")
    assert play(root=str(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "你冻死了。" in out
    assert "不该看到这段" not in out
    assert "你安全了" not in out              # 死亡分支抢占，不能继续到 safe


def test_fatal_redirect_from_optionless_scene_before_ending(tmp_path, monkeypatch, capsys):
    """致命场景无选项时仍须改道 —— 否则引擎会先判结局打印「（完）」。"""
    (tmp_path / "content").mkdir()
    (tmp_path / "content" / "c.yml").write_text(
        "pack: { id: c, name: c, version: 0.1.0, entry: start }\n"
        "scenes:\n"
        "  start:\n"
        "    title: 起点\n"
        "    text: 起点\n"
        "    choices:\n"
        "      - { text: 涉水, goto: freeze }\n"
        "  freeze:\n"
        "    title: 冰河\n"
        "    text: 不该看到这段\n"
        "    onEnter: { warmth: -100 }\n"     # 无选项，若先判结局就「（完）」
        "  dead:\n"
        "    title: 死亡\n"
        "    text: 你冻毙于河中。\n"
        "    choices:\n"
        "      - { text: 重来, goto: '@restart' }\n",
        encoding="utf-8",
    )
    (tmp_path / "dse.yml").write_text(
        "- id: scenes\n  config: { packs: [./content/c.yml] }\n"
        "- id: state\n  config:\n"
        "    initial: { warmth: 20 }\n"
        "    bounds: { warmth: { min: 0, max: 20 } }\n"
        "    fatal: [ { when: 'warmth <= 0', goto: dead } ]\n"
        "- id: io\n"
        "- id: engine\n  config: { entry: start, prompt: '> ' }\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DSE_INPUT", "1,1")
    assert play(root=str(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "你冻毙于河中。" in out
    assert "不该看到这段" not in out


# ------------------------------------------------------------- 随机源 / 入口

def test_combat_rng_uses_engine_rng_not_global():
    ctx = create_engine(FIXTURES / "battle")
    try:
        combat, engine = ctx.services["combat"], ctx.services["engine"]
        assert combat._rng() is engine.rng
        attacker, defender = {"atk": 10, "crit": 0.5, "def": 0}, {"def": 0}
        engine.rng = random.Random(7)
        first = combat.roll_damage(attacker, defender)
        random.seed(999)                    # 全局随机源变化不得影响结果
        engine.rng = random.Random(7)
        assert combat.roll_damage(attacker, defender) == first
    finally:
        ctx.dispose()


def test_create_engine_entry_does_not_pollute_process_env(monkeypatch):
    monkeypatch.delenv("DSE_ENTRY", raising=False)
    ctx = create_engine(FIXTURES / "mini", entry="cfg-entry")
    try:
        assert "DSE_ENTRY" not in os.environ
        assert ctx.services["engine"].entry == "cfg-entry"
    finally:
        ctx.dispose()


def test_explicit_dse_entry_still_overrides(monkeypatch):
    monkeypatch.setenv("DSE_ENTRY", "env-entry")
    ctx = create_engine(FIXTURES / "mini", entry="cfg-entry")
    try:
        assert ctx.services["engine"].entry == "env-entry"
    finally:
        ctx.dispose()


# ------------------------------------------------------------ 阅读版 HTML 出口

def test_mode_reading_exits_from_declared_transitions():
    scenes = {
        "fight": {"mode": "battle", "text": "x",
                  "battle": {"enemy": "wolf", "onWin": "win", "onLose": "lose",
                             "onFlee": "start"}},
        "talk": {"mode": "dialogue", "text": "y",
                 "dialogue": {"onEnd": "after", "notes": 2}},
        "normal": {"text": "z", "choices": [{"text": "go", "goto": "fight"}]},
        "noexit": {"mode": "trade", "text": "w", "trade": {"days": 2}},
    }
    exits = mode_reading_exits(scenes)
    assert [e["to"] for e in exits["fight"]] == ["win", "lose", "start"]
    assert [e["to"] for e in exits["talk"]] == ["after"]
    assert "normal" not in exits and "noexit" not in exits
    warnings = find_unsupported(scenes)
    assert any("mode=battle" in w and "阅读版" in w for w in warnings)
    assert any("无声明出口" in w for w in warnings)


def test_render_html_embeds_guards_and_no_dead_end():
    scenes = {
        "start": {"text": "起", "choices": [{"text": "打", "goto": "fight"}]},
        "fight": {"mode": "battle", "text": "战",
                  "battle": {"onWin": "win"}},
        "win": {"text": "胜"},
    }
    html = render_html(
        scenes, "start", {"hp": 20},
        bounds={"hp": {"min": 0, "max": 20}},
        fatal=[{"when": "hp <= 0", "goto": "dead"}],
    )
    payload = json.loads(re.search(r"const GAME = (\{.*?\});\n", html, re.S).group(1))
    assert payload["bounds"] == {"hp": {"min": 0, "max": 20}}
    assert payload["fatal"][0]["when"] == "hp <= 0"
    assert payload["readingExits"]["fight"][0]["to"] == "win"
    assert "到此为止" not in html
    assert "「阅读版」" in html
    assert "clampState()" in html and "fatalTarget()" in html
