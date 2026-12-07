"""HTTP API + SSE 宿主骨架（P7）：标准库实现，零新增依赖。

- `GET /`        最小 Web 页面（脚本输入 + EventSource）
- `GET /health`  健康检查
- `POST /run`    {"script": "1,2"} → 一次性跑完，返回最终场景/转录
- `GET /events`  ?script=1,2 → SSE 流式返回每行转录，最后 `event: end`
"""

from __future__ import annotations

import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .runner import SessionRunner
from .web import PAGE


def _script_of(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if isinstance(raw, str):
        return [part.strip() for part in raw.replace("\n", ",").split(",") if part.strip()]
    return []


def create_server(root: str | Path, host: str = "127.0.0.1", port: int = 0):
    """创建 HTTP 服务器（不阻塞）。返回 server（含 .runner），调用方负责 shutdown。"""
    runner = SessionRunner(root)

    class Handler(BaseHTTPRequestHandler):
        server_version = "dse-host/0.1"

        def log_message(self, *args):  # 静默
            return

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                body = PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path == "/health":
                self._send_json(200, {"ok": True})
                return
            if parsed.path == "/events":
                script = _script_of(parse_qs(parsed.query).get("script", [""])[0])
                self._stream(script)
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            if urlparse(self.path).path != "/run":
                self._send_json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("content-length") or 0)
                payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError) as exc:
                self._send_json(400, {"error": f"invalid json: {exc}"})
                return
            script = _script_of(payload.get("script"))
            try:
                result = runner.run(script, session_id=payload.get("session_id"))
            except Exception as exc:  # noqa: BLE001 — API 边界统一转 500
                self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self._send_json(200, result.to_dict())

        def _stream(self, script: list[str]) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            events: "queue.Queue[tuple[str, dict] | None]" = queue.Queue()

            def emit(line: str) -> None:
                events.put(("line", {"line": line}))

            def work() -> None:
                try:
                    result = runner.run(script, on_output=emit)
                    events.put(("end", result.to_dict()))
                except Exception as exc:  # noqa: BLE001
                    events.put(("error", {"error": f"{type(exc).__name__}: {exc}"}))
                finally:
                    events.put(None)

            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            try:
                while True:
                    item = events.get(timeout=60)
                    if item is None:
                        break
                    kind, data = item
                    self.wfile.write(f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, queue.Empty):
                return
            finally:
                thread.join(timeout=5)

    server = ThreadingHTTPServer((host, port), Handler)
    server.runner = runner  # 便于调用方 close
    return server


def serve(root: str | Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = create_server(root, host, port)
    print(f"dse host: http://{host}:{server.server_port}/  (Ctrl+C 退出)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.runner.close()
