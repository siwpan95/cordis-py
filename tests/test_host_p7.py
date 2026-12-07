"""P7 宿主骨架：IO 契约 / SessionRunner / HTTP API / SSE / Discord / 四端一致性。"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
import yaml

from dse_core.host.api import create_server
from dse_core.host.discord import DiscordAdapter
from dse_core.host.runner import BufferIO, SessionRunner
from dse_core.plugins.console_io import ConsoleIO
from dse_core.sdk import create_engine

_PACK = {
    "pack": {"id": "t", "name": "t", "version": "0.1.0", "entry": "start"},
    "scenes": {
        "start": {"text": "起点", "choices": [
            {"text": "走向甲", "goto": "end-a"}, {"text": "走向乙", "goto": "end-b"}]},
        "end-a": {"text": "甲结局", "choices": [{"text": "再来", "goto": "@restart"}]},
        "end-b": {"text": "乙结局", "choices": [{"text": "再来", "goto": "@restart"}]},
    },
}


def _project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/t.yml]\n- id: state\n- id: io\n- id: engine\n",
        encoding="utf-8",
    )
    (proj / "content" / "t.yml").write_text(yaml.safe_dump(_PACK, allow_unicode=True), encoding="utf-8")
    return proj


@pytest.fixture
def server(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    httpd = create_server(proj, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        httpd.runner.close()
        thread.join(timeout=3)
        if old is not None:
            os.environ["DSE_INPUT"] = old


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as response:
        return response.status, response.read().decode("utf-8")


def _post(url, payload):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def _sse(base, script="1"):
    url = f"{base}/events?script={urllib.parse.quote(script)}"
    events = []
    with urllib.request.urlopen(url, timeout=20) as response:
        kind = None
        for raw in response:
            line = raw.decode("utf-8").rstrip("\n")
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                events.append((kind, json.loads(line[6:])))
    return events


# ------------------------------------------------------------ IO 契约

def test_buffer_io_contract():
    io = BufferIO(["1", "二"])
    io.session_bind("s-42")
    io.print("hello")
    io.blank()
    io.stream("a\nb")
    io.render_choice(1, "走")
    assert io.ask(">> ") == "1"
    assert io.async_ask(">> ") == "二"
    io.wake("插入")
    assert io.ask(">> ") == "插入"
    assert io.session_id == "s-42"
    assert io.choices == [(1, "走")]
    assert "hello" in io.transcript and "a" in io.transcript and "b" in io.transcript


def test_console_io_new_contract_methods(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DSE_INPUT", "answer")
    proj = _project(tmp_path)
    ctx = create_engine(proj)
    try:
        io = ctx.services["io"]
        io.render_choice(1, "选项")
        io.session_bind("s1")
        assert io.session_id == "s1"
        assert io.async_ask(">> ") == "answer"
        out = capsys.readouterr().out
        assert "[1] 选项" in out
    finally:
        ctx.dispose()


# ------------------------------------------------------------ SessionRunner

def test_runner_same_script_same_final(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    runner = SessionRunner(proj)
    try:
        result = runner.run(["1"])
        assert result.final_scene == "end-a"
        assert result.exit_code == 0
        assert result.transcript
    finally:
        runner.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


def test_runner_sessions_are_independent(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    runner = SessionRunner(proj)
    try:
        assert runner.run(["1"]).final_scene == "end-a"
        assert runner.run(["2"]).final_scene == "end-b"
    finally:
        runner.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


def test_runner_on_output_callback(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    runner = SessionRunner(proj)
    lines: list[str] = []
    try:
        runner.run(["1"], on_output=lines.append)
        assert any("起点" in line for line in lines)
    finally:
        runner.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


def test_runner_empty_script_quits(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    runner = SessionRunner(proj)
    try:
        result = runner.run([])
        assert result.final_scene == "start"
        assert result.exit_code == 0
    finally:
        runner.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


def test_runner_custom_session_id(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    runner = SessionRunner(proj)
    try:
        assert runner.run(["1"], session_id="abc").session_id == "abc"
    finally:
        runner.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


# ------------------------------------------------------------ HTTP API / SSE / Web

def test_api_health(server):
    base, _ = server
    status, body = _get(f"{base}/health")
    assert status == 200 and json.loads(body) == {"ok": True}


def test_api_web_page(server):
    base, _ = server
    status, body = _get(f"{base}/")
    assert status == 200
    assert "EventSource" in body and "/events" in body


def test_api_run(server):
    base, _ = server
    status, payload = _post(f"{base}/run", {"script": "1"})
    assert status == 200
    assert payload["final_scene"] == "end-a"
    assert payload["exit_code"] == 0
    assert payload["transcript"]


def test_api_bad_json(server):
    base, _ = server
    request = urllib.request.Request(f"{base}/run", data=b"{not json",
                                     headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(request, timeout=10)
    assert exc.value.code == 400


def test_api_404(server):
    base, _ = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(f"{base}/nope")
    assert exc.value.code == 404


def test_api_script_as_list(server):
    base, _ = server
    _, payload = _post(f"{base}/run", {"script": ["2"]})
    assert payload["final_scene"] == "end-b"


def test_sse_streams_lines_and_end(server):
    base, _ = server
    events = _sse(base, "1")
    kinds = [kind for kind, _ in events]
    assert "line" in kinds and kinds[-1] == "end"
    final = events[-1][1]
    assert final["final_scene"] == "end-a"


def test_sse_empty_script_ends_at_entry(server):
    base, _ = server
    events = _sse(base, "")
    assert events[-1][1]["final_scene"] == "start"


# ------------------------------------------------------------ Discord

def test_discord_parse_commands():
    assert DiscordAdapter.parse("1") == {"type": "choice", "index": 1}
    assert DiscordAdapter.parse("quit") == {"type": "quit"}
    assert DiscordAdapter.parse("你好") == {"type": "text", "text": "你好"}


def test_discord_format_choices():
    text = DiscordAdapter.format_choices([(1, "甲"), (2, "乙")])
    assert text == "1. 甲\n2. 乙"
    assert DiscordAdapter.format_choices([]) == "（无选项）"


def test_discord_run_script(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    adapter = DiscordAdapter(_project(tmp_path))
    try:
        payload = adapter.run_script(["1"])
        assert payload["final_scene"] == "end-a"
        assert payload["choices"]
        assert payload["messages"]
    finally:
        adapter.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


# ------------------------------------------------------------ 四端一致性

def test_four_hosts_same_script_same_final(tmp_path):
    old = os.environ.pop("DSE_INPUT", None)
    proj = _project(tmp_path)
    runner = SessionRunner(proj)
    httpd = create_server(proj, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    adapter = DiscordAdapter(proj)
    try:
        base = f"http://127.0.0.1:{httpd.server_port}"
        console = runner.run(["1"]).final_scene
        _, api = _post(f"{base}/run", {"script": "1"})
        sse = _sse(base, "1")[-1][1]
        discord = adapter.run_script(["1"])["final_scene"]
        assert console == api["final_scene"] == sse["final_scene"] == discord == "end-a"
    finally:
        adapter.close()
        httpd.shutdown()
        httpd.server_close()
        httpd.runner.close()
        thread.join(timeout=3)
        runner.close()
        if old is not None:
            os.environ["DSE_INPUT"] = old


def test_hosting_guide_exists():
    guide = Path(__file__).resolve().parents[1] / "docs" / "HOSTING.md"
    text = guide.read_text(encoding="utf-8")
    assert "stream" in text and "session_bind" in text and "DSE_SAVE_DIR" in text
