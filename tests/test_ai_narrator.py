"""P6 运行时 AI 插件：mode ai-dialogue / 预算 / 降级 / 缓存 / PII / 流式 / 静态边。"""

from __future__ import annotations

import os

import pytest
import yaml

from dse_core import sdk
from dse_core.ai.provider import Provider, ProviderError, StubNarrativeProvider, sanitize
from dse_core.cli import main
from dse_core.export_html import mode_reading_exits
from dse_core.plugins.ai_narrator import AiNarratorService, BudgetExceeded
from dse_core.plugins.console_io import ConsoleIO
from dse_core.schema import validate_pack
from dse_engine import Context, Service


def _make_project(tmp_path, *, ai_config=None, block=None):
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    manifest = [
        {"id": "scenes", "config": {"packs": ["./content/ai.yml"]}},
        {"id": "state", "config": {"initial": {"ai": {"last": "", "summary": ""}}}},
        {"id": "io"},
        {"id": "engine"},
        {"id": "ai-narrator", "config": ai_config or {"provider": "stub", "seed": 7}},
    ]
    (proj / "dse.yml").write_text(yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8")
    ai_block = {"fallback": "fb", "onEnd": "done", "maxTurns": 2, "prompt": "雾夜低语。"}
    for key, value in (block or {}).items():
        if value is None:
            ai_block.pop(key, None)
        else:
            ai_block[key] = value
    pack = {
        "pack": {"id": "ai", "name": "ai", "version": "0.1.0", "entry": "start"},
        "scenes": {
            "start": {"text": "雾夜。", "choices": [
                {"text": "走进雾里", "goto": "talk"}, {"text": "回头", "goto": "done"}]},
            "talk": {"mode": "ai-dialogue", "text": "雾里有人说话。", "aiDialogue": ai_block},
            "fb": {"text": "雾散了。", "choices": [{"text": "再来", "goto": "@restart"}]},
            "done": {"text": "天亮了。", "choices": [{"text": "再来", "goto": "@restart"}]},
        },
    }
    (proj / "content" / "ai.yml").write_text(yaml.safe_dump(pack, allow_unicode=True), encoding="utf-8")
    return proj


def _run(proj, monkeypatch, script="1,你好,再见,quit"):
    monkeypatch.setenv("DSE_INPUT", script)
    ctx = sdk.create_engine(proj)
    state = ctx.services["state"]
    engine = ctx.services["engine"]
    plugin = ctx.services["ai-narrator"]
    provider = plugin.provider
    engine.start()
    return ctx, state, engine, plugin, provider


# ------------------------------------------------------------ 注册 / schema

def test_plugin_registered_and_mode_edges():
    assert sdk._BUILTIN_PLUGINS["ai-narrator"] is AiNarratorService
    assert AiNarratorService.name == "ai-narrator"
    assert AiNarratorService.inject == ("state", "scenes", "io")
    from dse_core.modes import mode_edges, mode_block_key

    assert mode_edges("ai-dialogue") == ["onEnd", "fallback"]
    assert mode_block_key("ai-dialogue") == "aiDialogue"


def test_schema_requires_fallback():
    scene = {"text": "x", "mode": "ai-dialogue", "aiDialogue": {"onEnd": "end"}}
    assert any("fallback" in e for e in validate_pack({"s": scene}))


def test_schema_accepts_valid_ai_scene():
    scene = {"text": "x", "mode": "ai-dialogue",
             "aiDialogue": {"fallback": "end", "maxTurns": 2}}
    assert validate_pack({"s": scene}) == []


def test_export_html_lists_static_ai_exits():
    exits = mode_reading_exits({"talk": {
        "text": "x", "mode": "ai-dialogue",
        "aiDialogue": {"fallback": "fb", "onEnd": "done"},
    }})
    assert [e["to"] for e in exits["talk"]] == ["done", "fb"]


# ------------------------------------------------------------ provider / 装配

def test_stub_provider_default_and_effect_disposer(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]
    assert isinstance(plugin.provider, StubNarrativeProvider)
    assert len(ctx._listeners["scene/mode"]) == 1
    ctx.dispose_fiber("ai-narrator")
    assert plugin.provider is None
    assert plugin.cache == {}
    assert ctx._listeners["scene/mode"] == []
    ctx.dispose()


def test_unknown_provider_fails_loud(tmp_path):
    proj = _make_project(tmp_path, ai_config={"provider": "nope"})
    with pytest.raises(ValueError, match="未知 provider"):
        sdk.create_engine(proj)


def test_openai_without_base_fails_loud(tmp_path, monkeypatch):
    monkeypatch.delenv("DSE_AI_BASE_URL", raising=False)
    proj = _make_project(tmp_path, ai_config={"provider": "openai"})
    with pytest.raises(ValueError, match="baseUrl"):
        sdk.create_engine(proj)


# ------------------------------------------------------------ 对话流

def test_ai_dialogue_writes_state_and_redirects(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch)
    assert state.get("ai.last")
    assert "你好" in state.get("ai.summary")
    assert engine.current == "done"
    assert provider.calls == 2
    ctx.dispose()


def test_max_turns_limits_provider_calls(tmp_path, monkeypatch):
    proj = _make_project(tmp_path, block={"maxTurns": 1})
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch, "1,你好,第二句,quit")
    assert provider.calls == 1
    ctx.dispose()


def test_quit_ends_without_calling_provider(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch, "1,quit,quit")
    assert provider.calls == 0
    assert engine.current == "done"
    ctx.dispose()


def test_custom_state_key(tmp_path, monkeypatch):
    proj = _make_project(tmp_path, block={"stateKey": "ai.custom"})
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch)
    assert state.get("ai.custom")
    ctx.dispose()


def test_missing_on_end_uses_fallback(tmp_path, monkeypatch):
    proj = _make_project(tmp_path, block={"onEnd": None})
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch)
    assert engine.current == "fb"
    ctx.dispose()


# ------------------------------------------------------------ 预算 / 降级

def test_budget_exceeded_falls_back(tmp_path, monkeypatch):
    proj = _make_project(tmp_path, ai_config={"provider": "stub", "budget": 1})
    events: list[tuple] = []
    monkeypatch.setenv("DSE_INPUT", "1,你好,quit")
    ctx = sdk.create_engine(proj)
    ctx.on("ai/fallback", lambda *args: events.append(args))
    engine = ctx.services["engine"]
    provider = ctx.services["ai-narrator"].provider
    engine.start()
    assert engine.current == "fb"
    assert provider.calls == 0
    assert events and "预算" in events[0][1]
    ctx.dispose()


def test_provider_error_falls_back(tmp_path, monkeypatch):
    proj = _make_project(tmp_path, ai_config={
        "provider": "openai", "baseUrl": "http://127.0.0.1:9/v1", "timeout": 1,
    })
    events: list[tuple] = []
    monkeypatch.setenv("DSE_INPUT", "1,你好,quit")
    ctx = sdk.create_engine(proj)
    ctx.on("ai/fallback", lambda *args: events.append(args))
    engine = ctx.services["engine"]
    engine.start()
    assert engine.current == "fb"
    assert events
    ctx.dispose()


def test_direct_call_estimate_and_budget(tmp_path):
    proj = _make_project(tmp_path, ai_config={"provider": "stub", "budget": 10})
    ctx = sdk.create_engine(proj)
    try:
        plugin = ctx.services["ai-narrator"]
        with pytest.raises(BudgetExceeded):
            plugin._call("s", "很长" * 100, "sys")
    finally:
        ctx.dispose()


def test_empty_provider_response_falls_back(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]

    class Empty(Provider):
        name = "empty"

        def complete(self, system, user):
            return ""

    plugin.provider = Empty()
    with pytest.raises(ProviderError, match="空文本"):
        plugin._call("s", "prompt", "sys")
    ctx.dispose()


# ------------------------------------------------------------ 缓存 / 确定性

def test_cache_hit_avoids_second_call(tmp_path):
    proj = _make_project(tmp_path, ai_config={"provider": "stub", "seed": 3})
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]
    a = plugin._call("s", "same prompt", "sys")
    b = plugin._call("s", "same prompt", "sys")
    assert a == b
    assert plugin.provider.calls == 1
    ctx.dispose()


def test_cache_off_calls_twice(tmp_path):
    proj = _make_project(tmp_path, ai_config={"provider": "stub", "seed": 3, "cache": False})
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]
    plugin._call("s", "p", "sys")
    plugin._call("s", "p", "sys")
    assert plugin.provider.calls == 2
    ctx.dispose()


def test_same_seed_same_text_different_seed_differs():
    a = StubNarrativeProvider(7).complete("s", "p")
    b = StubNarrativeProvider(7).complete("s", "p")
    c = StubNarrativeProvider(8).complete("s", "p")
    assert a == b
    assert a != c


def test_flow_is_reproducible_across_three_runs(tmp_path, monkeypatch):
    sequences = []
    for _ in range(3):
        proj = _make_project(tmp_path / str(len(sequences)))
        monkeypatch.setenv("DSE_INPUT", "1,你好,再见,quit")
        ctx = sdk.create_engine(proj)
        ctx.enable_trace(events=["scene/enter"])
        engine = ctx.services["engine"]
        engine.start()
        sequences.append([r["event"] for r in ctx.trace_records()])
        ctx.dispose()
    assert sequences[0] == sequences[1] == sequences[2]


# ------------------------------------------------------------ PII / 流式

def test_sanitize_masks_phone_email_id():
    text = "电话 13812345678，邮箱 a.b@example.com，身份证 110101199001011234"
    masked = sanitize(text)
    assert "13812345678" not in masked
    assert "a.b@example.com" not in masked
    assert "110101199001011234" not in masked
    assert "[手机号]" in masked and "[邮箱]" in masked and "[身份证]" in masked


def test_prompt_is_sanitized_before_provider(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]
    seen: list[str] = []

    class Spy(Provider):
        name = "spy"

        def complete(self, system, user):
            seen.append(user)
            return "好的 13800000000"

    plugin.provider = Spy()
    text = plugin._call("s", "我的电话是 13812345678", "sys")
    assert "[手机号]" in seen[0]
    assert "13800000000" not in text
    ctx.dispose()


def test_io_stream_is_used(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    called: list[str] = []
    monkeypatch.setattr(ConsoleIO, "stream", lambda self, text: called.append(text))
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch)
    assert called
    ctx.dispose()


def test_io_without_stream_falls_back_to_print(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]

    class BareIO:
        def print(self, text=""):
            pass

        def blank(self):
            pass

        def ask(self, prompt=""):
            return "quit"

    plugin.ctx.services["io"] = BareIO()  # 模拟旧 IO 适配器（无 stream）
    result = plugin._run("talk", {"title": "x", "text": "y",
                                  "aiDialogue": {"fallback": "fb", "onEnd": "done"}},
                         {"fallback": "fb", "onEnd": "done"})
    assert result["redirect"] == "done"
    ctx.dispose()


def test_dispose_leaves_no_listener_or_provider(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    plugin = ctx.services["ai-narrator"]
    ctx.dispose_fiber("ai-narrator")
    assert ctx.fibers["ai-narrator"]["state"] == "DISPOSED"
    assert ctx._listeners["scene/mode"] == []
    assert plugin.provider is None
    ctx.dispose()


# ------------------------------------------------------------ 静态边 / 内容门

def test_traverse_and_coverage_use_static_ai_edges(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    assert main(["check", "--root", str(proj)]) == 0
    assert main(["traverse", "--root", str(proj)]) == 0
    assert main(["coverage", "--root", str(proj)]) == 0


def test_doctor_reports_missing_ai_plugin(tmp_path, capsys):
    proj = _make_project(tmp_path)
    data = yaml.safe_load((proj / "dse.yml").read_text(encoding="utf-8"))
    (proj / "dse.yml").write_text(
        yaml.safe_dump([item for item in data if item["id"] != "ai-narrator"], allow_unicode=True),
        encoding="utf-8",
    )
    assert main(["doctor", "--root", str(proj)]) == 1
    assert "ai-narrator" in capsys.readouterr().err


def test_runtime_without_plugin_fails_loud(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    data = yaml.safe_load((proj / "dse.yml").read_text(encoding="utf-8"))
    (proj / "dse.yml").write_text(
        yaml.safe_dump([item for item in data if item["id"] != "ai-narrator"], allow_unicode=True),
        encoding="utf-8",
    )
    monkeypatch.setenv("DSE_INPUT", "1,quit")
    ctx = sdk.create_engine(proj)
    try:
        engine = ctx.services["engine"]
        engine.start()
        assert engine.exit_code == 1  # 引擎捕获后停局，不让静默 continue
    finally:
        ctx.dispose()


def test_missing_fallback_and_on_end_raises(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    try:
        plugin = ctx.services["ai-narrator"]
        with pytest.raises(ValueError, match="缺少 aiDialogue.onEnd / fallback"):
            plugin._run("talk", {"title": "x", "text": "y"}, {})
    finally:
        ctx.dispose()


def test_token_spend_stays_within_budget(tmp_path):
    proj = _make_project(tmp_path, ai_config={"provider": "stub", "budget": 5000})
    ctx = sdk.create_engine(proj)
    try:
        plugin = ctx.services["ai-narrator"]
        plugin._call("s1", "短提示", "sys")
        plugin._call("s2", "另一个提示", "sys")
        assert 0 < plugin.spent <= 5000
    finally:
        ctx.dispose()


def test_cache_key_includes_scene_id(tmp_path):
    proj = _make_project(tmp_path)
    ctx = sdk.create_engine(proj)
    try:
        plugin = ctx.services["ai-narrator"]
        plugin._call("s1", "same", "sys")
        plugin._call("s2", "same", "sys")
        assert plugin.provider.calls == 2
    finally:
        ctx.dispose()


def test_ai_summary_limited_to_last_six_lines(tmp_path, monkeypatch):
    proj = _make_project(tmp_path, block={"maxTurns": 3})
    ctx, state, engine, plugin, provider = _run(proj, monkeypatch, "1,a,b,c,quit")
    summary = state.get("ai.summary") or ""
    assert len(summary.splitlines()) <= 6
    ctx.dispose()
