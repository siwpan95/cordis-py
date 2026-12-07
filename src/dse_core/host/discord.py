"""Discord 适配器骨架（P7）：只做消息格式/命令解析/会话运行，不接网关。

真正上线时由宿主读取 `DISCORD_BOT_TOKEN` 并调用 `run_script()`；
本仓不内置 token、不发任何网络请求（P8 再接网关）。
"""

from __future__ import annotations

from pathlib import Path

from .runner import SessionResult, SessionRunner


class DiscordAdapter:
    def __init__(self, root: str | Path):
        self.runner = SessionRunner(root)

    @staticmethod
    def format_choices(choices: list[tuple[int, str]]) -> str:
        return "\n".join(f"{index}. {text}" for index, text in choices) or "（无选项）"

    @staticmethod
    def parse(text: str) -> dict:
        value = str(text).strip()
        if value.lower() in ("quit", "exit", "退出"):
            return {"type": "quit"}
        if value.isdigit():
            return {"type": "choice", "index": int(value)}
        return {"type": "text", "text": value}

    def run_script(self, script: list[str], *, session_id: str | None = None) -> dict:
        result: SessionResult = self.runner.run(script, session_id=session_id)
        return {
            "messages": result.transcript,
            "choices": self.format_choices(result.choices),
            "final_scene": result.final_scene,
            "exit_code": result.exit_code,
        }

    def close(self) -> None:
        self.runner.close()
