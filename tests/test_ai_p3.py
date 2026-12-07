"""P3 AI 工具链：PackSpec / 离线 stub / provider / 六门禁 / explain / ai test / ai i18n。

验收口径（ROADMAP P3）：
- CI 断网无密钥全绿（stub 覆盖所有 AI 命令）；
- 100 场景包过门；悬空跳转 / 危险内容被拦且不落盘；
- 同一 spec + seed 结构可复现。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
import yaml

from dse_core.ai.explain import collect
from dse_core.ai.generate import run_generate, run_gates, scan_pack
from dse_core.ai.provider import OpenAICompatProvider, Provider, ProviderError, get_provider
from dse_core.ai.spec import load_spec, normalize_spec, validate_spec
from dse_core.ai.stub import build_pack
from dse_core.ai.tooling import build_scripts
from dse_core.cli import main

_BASE = """- id: scenes
  config:
    packs: []
- id: state
  config:
    initial: {}
- id: io
- id: engine
"""

_SPEC = {
    "id": "mist-gate",
    "name": "雾门",
    "targetScenes": 12,
    "tone": "冷峻、潮湿",
    "seed": 42,
    "state": {"hp": {"initial": 20}},
    "endings": [
        {"id": "end-through", "intent": "穿过雾门"},
        {"id": "end-turn", "intent": "掉头返回"},
    ],
}


def _project(tmp_path, name="proj"):
    proj = tmp_path / name
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(_BASE, encoding="utf-8")
    return proj


def _spec_file(tmp_path, spec=None):
    path = tmp_path / "spec.yml"
    path.write_text(yaml.safe_dump({"spec": spec or _SPEC}, allow_unicode=True), encoding="utf-8")
    return path


def _args(root, spec="spec.yml", **kw):
    base = dict(root=str(root), spec=str(spec), provider="stub", seed=None,
                dry_run=False, force=False, out=None)
    base.update(kw)
    return SimpleNamespace(**base)


class FixedProvider(Provider):
    name = "fixed"

    def __init__(self, text):
        self.text = text

    def complete(self, system, user):
        return self.text


class BrokenProvider(Provider):
    name = "broken"

    def complete(self, system, user):
        raise ProviderError("模拟端点不可用")


# ------------------------------------------------------------ PackSpec / stub

def test_spec_validation_and_defaults():
    assert validate_spec(_SPEC) == []
    problems = validate_spec({"id": "Bad ID", "endings": []})
    assert any("命名规范" in p for p in problems)
    assert any("endings" in p for p in problems)
    spec = normalize_spec(_SPEC)
    assert spec["state"] == {"hp": 20}
    assert spec["requires"]["modes"] == ["normal"]


def test_spec_rejects_reserved_ending_id():
    problems = validate_spec({**_SPEC, "endings": [{"id": "s1", "intent": "x"}]})
    assert any("中间场景" in p for p in problems)


def test_load_spec_roundtrip(tmp_path):
    spec = load_spec(_spec_file(tmp_path))
    assert spec["id"] == "mist-gate" and spec["seed"] == 42


def test_stub_is_deterministic():
    a = build_pack(normalize_spec(_SPEC))
    b = build_pack(normalize_spec(_SPEC))
    assert a == b
    c = build_pack(normalize_spec({**_SPEC, "seed": 43}))
    assert a["scenes"] != c["scenes"]


def test_stub_hundred_scenes_structure():
    spec = normalize_spec({**_SPEC, "targetScenes": 100, "endings": [
        {"id": "end-a", "intent": "甲"}, {"id": "end-b", "intent": "乙"},
    ]})
    pack = build_pack(spec)
    assert len(pack["scenes"]) == 100
    for ending in spec["endings"]:
        assert ending["id"] in pack["scenes"]


# ------------------------------------------------------------ 门禁与合并

def test_generate_stub_passes_gates_and_merges(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DSE_AI_BASE_URL", raising=False)
    proj = _project(tmp_path)
    assert main(["ai", "generate", str(_spec_file(tmp_path)), "--root", str(proj)]) == 0
    capsys.readouterr()
    target = proj / "content" / "mist-gate.yml"
    assert target.is_file()
    manifest = (proj / "dse.yml").read_text(encoding="utf-8")
    assert "./content/mist-gate.yml" in manifest
    assert "hp: 20" in manifest
    assert main(["check", "--root", str(proj)]) == 0, capsys.readouterr().err
    assert main(["traverse", "--root", str(proj)]) == 0, capsys.readouterr().err
    assert main(["coverage", "--root", str(proj)]) == 0, capsys.readouterr().err


def test_generate_hundred_scenes(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DSE_AI_BASE_URL", raising=False)
    proj = _project(tmp_path)
    spec = {**_SPEC, "targetScenes": 100}
    rc = main(["ai", "generate", str(_spec_file(tmp_path, spec)), "--root", str(proj)])
    assert rc == 0, capsys.readouterr().err
    data = yaml.safe_load((proj / "content" / "mist-gate.yml").read_text(encoding="utf-8"))
    assert len(data["scenes"]) == 100


def test_bad_pack_blocked_and_not_written(tmp_path, capsys):
    proj = _project(tmp_path)
    bad = """pack: {id: bad, name: bad, version: 0.1.0, entry: start}
scenes:
  start: {text: 开始, choices: [{text: 走, goto: nowhere}]}
"""
    spec = normalize_spec({"id": "bad", "name": "bad",
                           "endings": [{"id": "end", "intent": "结束"}]})
    assert run_generate(_args(proj), provider=FixedProvider(bad), spec=spec) == 1
    assert not (proj / "content" / "bad.yml").exists()
    assert not (proj / ".drafts").exists()
    # 六道门仍全部给出结论（不崩栈）
    assert "find_dangling" in capsys.readouterr().out


def test_force_writes_only_draft(tmp_path):
    proj = _project(tmp_path)
    bad = """pack: {id: bad, name: bad, version: 0.1.0, entry: start}
scenes:
  start: {text: 开始, choices: [{text: 走, goto: nowhere}]}
"""
    spec = normalize_spec({"id": "bad", "name": "bad",
                           "endings": [{"id": "end", "intent": "结束"}]})
    assert run_generate(_args(proj, force=True), provider=FixedProvider(bad), spec=spec) == 1
    assert (proj / ".drafts" / "bad.draft.yml").is_file()
    assert not (proj / "content" / "bad.yml").exists()


def test_scan_blocks_executable_content(tmp_path, capsys):
    proj = _project(tmp_path)
    evil = """pack: {id: evil, name: evil, version: 0.1.0, entry: start}
scenes:
  start: {text: '__import__("os").system("x")', choices: [{text: 走, goto: end}]}
  end: {text: 完, choices: [{text: 再来, goto: '@restart'}]}
"""
    spec = normalize_spec({"id": "evil", "name": "evil",
                           "endings": [{"id": "end", "intent": "完"}]})
    assert run_generate(_args(proj), provider=FixedProvider(evil), spec=spec) == 1
    assert not (proj / "content" / "evil.yml").exists()
    assert "双下划线" in capsys.readouterr().out


def test_scan_pack_flags_path_traversal():
    findings = scan_pack({"scenes": {"s": {"text": "../../etc/passwd"}}})
    assert any(f["pattern"] == "路径穿越" for f in findings)


def test_provider_error_no_write(tmp_path):
    proj = _project(tmp_path)
    spec = normalize_spec(_SPEC)
    assert run_generate(_args(proj), provider=BrokenProvider(), spec=spec) == 1
    assert not (proj / "content" / "mist-gate.yml").exists()


def test_dry_run_writes_nothing(tmp_path, capsys):
    proj = _project(tmp_path)
    spec = normalize_spec(_SPEC)
    assert run_generate(_args(proj, dry_run=True), provider=FixedProvider(yaml.safe_dump(
        build_pack(spec), allow_unicode=True)), spec=spec) == 0
    assert "[ai] dry-run" in capsys.readouterr().out
    assert not (proj / "content" / "mist-gate.yml").exists()


def test_existing_target_refused(tmp_path, capsys):
    proj = _project(tmp_path)
    (proj / "content" / "mist-gate.yml").write_text("pack: {}", encoding="utf-8")
    spec = normalize_spec(_SPEC)
    assert run_generate(_args(proj), provider=FixedProvider(yaml.safe_dump(
        build_pack(spec), allow_unicode=True)), spec=spec) == 1
    assert "目标已存在" in capsys.readouterr().err


def test_gates_report_all_seven(tmp_path):
    proj = _project(tmp_path)
    spec = normalize_spec(_SPEC)
    report = run_gates(proj, build_pack(spec), spec)
    assert [g["name"] for g in report["gates"]] == [
        "scan", "validate_pack", "validate_scenes", "find_dangling", "check", "traverse", "coverage",
    ]
    assert report["ok"] is True


# ------------------------------------------------------------ provider

def test_provider_auto_and_openai(monkeypatch):
    monkeypatch.delenv("DSE_AI_BASE_URL", raising=False)
    assert get_provider(normalize_spec(_SPEC)).name == "stub"
    monkeypatch.setenv("DSE_AI_BASE_URL", "http://127.0.0.1:9/v1")
    assert get_provider(normalize_spec(_SPEC)).name == "openai_compat"


def test_openai_compat_against_local_endpoint():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("content-length") or 0)
            self.rfile.read(length)
            body = json.dumps({"choices": [{"message": {"content": "你好"}}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/v1"
        provider = OpenAICompatProvider(base, "test-model")
        assert provider.complete("sys", "user") == "你好"
    finally:
        server.shutdown()
        thread.join(timeout=2)


# ------------------------------------------------------------ explain / ai test / ai i18n

def test_explain_healthy_project(tmp_path):
    proj = _project(tmp_path)
    (proj / "content" / "p.yml").write_text(
        "pack: {id: t, name: t, version: 0.1.0, entry: start}\n"
        "scenes:\n  start: {text: 开始, choices: [{text: 走, goto: end}]}\n"
        "  end: {text: 完, choices: [{text: 再来, goto: '@restart'}]}\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    assert collect(proj) == []


def test_explain_reports_actionable_items(tmp_path):
    proj = _project(tmp_path)
    (proj / "content" / "p.yml").write_text(
        "pack: {id: t, name: t, version: 0.1.0, entry: start}\n"
        "scenes:\n  start: {text: 开始, choices: [{text: 走, goto: nowhere}]}\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    items = collect(proj)
    assert items and any("跳转目标没有定义" in item["meaning"] for item in items)


def test_ai_test_scripts_execute(tmp_path, capsys):
    proj = _project(tmp_path)
    (proj / "content" / "p.yml").write_text(
        "pack: {id: t, name: t, version: 0.1.0, entry: start}\n"
        "scenes:\n"
        "  start: {text: 开始, choices: [{text: 走, goto: end}]}\n"
        "  end: {text: 完, choices: [{text: 再来, goto: '@restart'}]}\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    scripts = build_scripts(proj)
    assert "end" in scripts and scripts["end"]["script"] == "1"
    assert main(["test", "--root", str(proj), "--script", "1", "--expect-scene", "end"]) == 0


def test_ai_i18n_incremental(tmp_path):
    proj = _project(tmp_path)
    (proj / "content" / "p.yml").write_text(
        "pack: {id: t, name: t, version: 0.1.0, entry: start}\n"
        "scenes:\n  start: {text: 开始, choices: [{text: 走, goto: end}]}\n"
        "  end: {text: 完}\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    assert main(["ai", "i18n", "--root", str(proj), "--locale", "en-US"]) == 0
    table = yaml.safe_load((proj / "i18n" / "en-US.yml").read_text(encoding="utf-8"))
    assert table["start.text"] == "[en-US] 开始"
    assert main(["ai", "i18n", "--root", str(proj), "--locale", "en-US"]) == 0
    # 第二次不重译（增量保留）：文件仍保留第一次的译值
    table2 = yaml.safe_load((proj / "i18n" / "en-US.yml").read_text(encoding="utf-8"))
    assert table2["start.text"] == "[en-US] 开始"


def test_analyze_summary(tmp_path, capsys):
    proj = _project(tmp_path)
    (proj / "content" / "p.yml").write_text(
        "pack: {id: t, name: t, version: 0.1.0, entry: start}\n"
        "scenes:\n  start: {text: 开始, choices: [{text: 走, goto: end}]}\n  end: {text: 完}\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    (proj / "telemetry.jsonl").write_text(
        '{"event":"session/start"}\n{"event":"scene/enter","scene":"start"}\n'
        '{"event":"choice/made","scene":"start","choice":"走"}\n{"event":"engine/end","scene":"end"}\n',
        encoding="utf-8",
    )
    assert main(["analyze", "--root", str(proj), "--summary"]) == 0
    assert "摘要" in capsys.readouterr().out
