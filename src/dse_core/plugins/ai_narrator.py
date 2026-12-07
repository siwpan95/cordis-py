"""ai-narrator —— 运行时 AI 叙事插件（P6 / A2）。

原则：**AI 只产文本，不产 goto**。所有流转仍由场景的静态边
（`aiDialogue.onEnd` / `aiDialogue.fallback`）决定，因此 `coverage` 永远有意义。

- provider 注册走 `self.effect(...)`：卸载插件时 provider / 缓存自动撤销；
- 预算（budget）/ 超时 / 失败 / 超额 → 广播 `ai/fallback` 并跳静态兜底场景；
- 响应缓存 + 固定 seed：同一剧本 + 同一 seed 的流转序列可复现；
- 流式输出走 IO 的 `stream()` 能力（P6 定义接口，P7 可替换为真流式）；
- PII（手机/邮箱/身份证）在 provider 层统一清洗。
"""

from __future__ import annotations

import os

from ..ai.provider import (
    OpenAICompatProvider,
    ProviderError,
    StubNarrativeProvider,
    sanitize,
)
from ..runtime import Service


class BudgetExceeded(ProviderError):
    """单局 token 预算超限（继承 ProviderError，统一走降级路径）。"""


class AiNarratorService(Service):
    """运行时 AI 叙事（ctx.ai-narrator），接管 mode: ai-dialogue。"""

    name = "ai-narrator"
    inject = ("state", "scenes", "io")
    config_schema = {
        "properties": {
            "provider": {"type": "str", "default": "auto"},   # stub / openai / local / auto
            "model": {"type": "str", "default": "dse-ai"},
            "baseUrl": {"type": "str"},                        # 兼容端点；key 只读 env
            "maxTokens": {"type": "int", "default": 200},
            "budget": {"type": "int", "default": 20000},       # 单局 token 上限
            "timeout": {"type": "float", "default": 90},
            "temperature": {"type": "float", "default": 0.8},
            "topP": {"type": "float", "default": 1.0},
            "seed": {"type": "int", "default": 42},
            "cache": {"type": "bool", "default": True},
            "system": {"type": "str",
                       "default": "你是中文互动小说的叙述者，写 2-3 句，不加解释、不列选项。"},
        }
    }

    def setup(self) -> None:
        self.provider = None
        self.cache: dict[tuple[str, str], str] = {}
        self.spent = 0
        self.effect(self._install_provider)   # provider 生命周期纳入 effect 契约
        self.on("scene/mode", self._on_mode)

    # ------------------------------------------------------------ provider

    def _build_provider(self):
        name = str(self.config.get("provider") or "auto").lower()
        base = str(self.config.get("baseUrl") or os.environ.get("DSE_AI_BASE_URL") or "").strip()
        model = str(self.config.get("model") or "dse-ai")
        seed = int(self.config.get("seed") or 42)
        timeout = float(self.config.get("timeout") or 90)
        if name == "stub":
            return StubNarrativeProvider(seed)
        if name == "auto":
            return StubNarrativeProvider(seed) if not base else OpenAICompatProvider(
                base, model, os.environ.get("DSE_AI_API_KEY") or None, timeout
            )
        if name in ("openai", "local"):
            if not base:
                raise ValueError("ai-narrator: provider=openai/local 需要 baseUrl 或 DSE_AI_BASE_URL")
            return OpenAICompatProvider(base, model, os.environ.get("DSE_AI_API_KEY") or None, timeout)
        raise ValueError(f"ai-narrator: 未知 provider {name}（stub/openai/local/auto）")

    def _install_provider(self):
        self.provider = self._build_provider()

        def uninstall() -> None:
            self.provider = None
            self.cache.clear()
            self.spent = 0

        return uninstall

    # ------------------------------------------------------------ mode 接管

    def _on_mode(self, scene_id: str, scene: dict, mode: str):
        if mode != "ai-dialogue":
            return None
        block = scene.get("aiDialogue") or {}
        return self._run(scene_id, scene, block)

    def _run(self, scene_id: str, scene: dict, block: dict) -> dict:
        state = self.ctx.state
        io = self.ctx.io
        fallback = str(block.get("fallback") or "")
        on_end = str(block.get("onEnd") or fallback)
        state_key = str(block.get("stateKey") or "ai.last")
        max_turns = max(1, min(20, int(block.get("maxTurns") or 3)))
        base_prompt = str(block.get("prompt") or scene.get("text") or "")
        system = str(self.config.get("system") or "")

        io.blank()
        io.print(f"── {state.interpolate(scene.get('title') or scene_id)} ──")
        io.print(state.interpolate(scene.get("text") or ""))
        io.blank()

        history: list[str] = []
        for _turn in range(max_turns):
            try:
                user = io.ask("你说：")
            except Exception:  # noqa: BLE001 — IO 异常也按退出处理
                user = "quit"
            if str(user).strip().lower() in ("quit", "exit", "结束", "退出"):
                break
            prompt = "\n".join([
                state.interpolate(base_prompt),
                *history,
                f"玩家：{user}",
                "续写 2-3 句，留悬念。",
            ])
            try:
                text = self._call(scene_id, prompt, system)
            except ProviderError as exc:
                return self._fallback(scene_id, fallback, exc)
            history.extend([f"玩家：{user}", f"叙述：{text}"])
            state.set(state_key, text)
            state.set("ai.summary", "\n".join(history[-6:]))
            stream = getattr(io, "stream", None)
            if callable(stream):
                stream(text)
            else:
                io.print(text)
            io.blank()

        target = on_end
        if not target:
            raise ValueError(f'ai-dialogue 场景 "{scene_id}" 缺少 aiDialogue.onEnd / fallback')
        return {"redirect": target}

    # ------------------------------------------------------------ 生成与预算

    def _call(self, scene_id: str, prompt: str, system: str) -> str:
        if self.provider is None:
            raise ProviderError("provider 未安装")
        key = (scene_id, prompt)
        if bool(self.config.get("cache", True)) and key in self.cache:
            return self.cache[key]

        budget = int(self.config.get("budget") or 20000)
        max_tokens = int(self.config.get("maxTokens") or 200)
        if self.spent + max_tokens > budget:
            raise BudgetExceeded(f"token 预算不足（已用 {self.spent} / 上限 {budget}）")

        safe_prompt = sanitize(prompt)
        text = self.provider.complete(sanitize(system), safe_prompt)
        if not str(text).strip():
            raise ProviderError("provider 返回空文本")
        text = sanitize(str(text).strip())

        cost = self._estimate(safe_prompt) + self._estimate(text)
        self.spent += cost
        if self.spent > budget:
            raise BudgetExceeded(f"token 预算超限（本次后 {self.spent} / 上限 {budget}）")
        if bool(self.config.get("cache", True)):
            self.cache[key] = text
        return text

    @staticmethod
    def _estimate(text: str) -> int:
        # 粗估：中文按 2 字符/token，英文按 4 字符/token；只用于预算护栏，不追求精确
        stripped = str(text)
        return max(1, len(stripped) // 2)

    def _fallback(self, scene_id: str, target: str, exc: Exception) -> dict:
        self.ctx.emit("ai/fallback", scene_id, f"{type(exc).__name__}: {exc}")
        self.ctx.io.print(f"  （AI 暂不可用，转入静态兜底：{target or '—'}）")
        if not target:
            raise ValueError(f'ai-dialogue 场景 "{scene_id}" 缺少 aiDialogue.fallback')
        return {"redirect": target}
