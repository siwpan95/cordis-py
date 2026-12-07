"""会话运行器：一个会话 = 一个 isolate 子域 + 一个 BufferIO。

引擎本身不知道宿主存在：宿主只替换 `io` 服务，其余插件/内容/存档机制不变。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..sdk import create_engine


class BufferIO:
    """无终端 IO：脚本输入 + 转录输出；实现 P7 IO 契约（含 stream/async_ask）。"""

    def __init__(self, script: list[str] | None = None,
                 on_output: Callable[[str], None] | None = None):
        self.script = list(script or [])
        self.transcript: list[str] = []
        self.choices: list[tuple[int, str]] = []
        self.session_id = ""
        self._on_output = on_output

    def _emit(self, text: str) -> None:
        self.transcript.append(text)
        if self._on_output is not None:
            self._on_output(text)

    def print(self, text: str = "") -> None:
        self._emit(str(text))

    def blank(self) -> None:
        self._emit("")

    def stream(self, text: str) -> None:
        for line in str(text).splitlines() or [""]:
            self._emit(line)

    def render_choice(self, index: int, text: str) -> None:
        self.choices.append((index, text))
        self._emit(f"  [{index}] {text}")

    def ask(self, prompt: str = "> ") -> str:
        if self.script:
            value = self.script.pop(0)
        else:
            value = "quit"
        self._emit(f"{prompt}{value}")
        return value

    def async_ask(self, prompt: str = "> ") -> str:
        return self.ask(prompt)

    def session_bind(self, session_id: str) -> None:
        self.session_id = str(session_id)

    def wake(self, text: str = "") -> None:
        self.script.insert(0, text)


@dataclass
class SessionResult:
    session_id: str
    final_scene: str
    exit_code: int
    transcript: list[str] = field(default_factory=list)
    choices: list[tuple[int, str]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "final_scene": self.final_scene,
            "exit_code": self.exit_code,
            "transcript": self.transcript,
            "choices": [{"index": i, "text": t} for i, t in self.choices],
        }


class SessionRunner:
    """会话工厂：每个会话一个 isolate 子域（独立 scenes/state/engine），事件总线隔离。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._parent = create_engine(self.root)
        self._counter = 0

    def new_session(self, script: list[str] | None = None, *,
                    on_output: Callable[[str], None] | None = None,
                    session_id: str | None = None) -> tuple[str, object, BufferIO]:
        self._counter += 1
        sid = session_id or f"s{self._counter}"
        names = [cls.name for cls, _cfg in self._parent._plugins]
        child = self._parent.isolate(*names, events=True)
        for cls, cfg in self._parent._plugins:
            child.plugin(cls, cfg)
        child.start()
        io = BufferIO(script, on_output=on_output)
        io.session_bind(sid)
        child.services["io"] = io
        return sid, child, io

    def run(self, script: list[str] | None = None, *, session_id: str | None = None,
            on_output: Callable[[str], None] | None = None) -> SessionResult:
        sid, child, io = self.new_session(script, on_output=on_output, session_id=session_id)
        try:
            engine = child.services["engine"]
            engine.start()
            return SessionResult(sid, str(engine.current), int(engine.exit_code),
                                 list(io.transcript), list(io.choices))
        finally:
            child.dispose()

    def close(self) -> None:
        self._parent.dispose()
