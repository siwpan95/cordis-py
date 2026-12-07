"""Provider 适配层（P3）：离线 stub / OpenAI 兼容 HTTP / 本地模型（同兼容端点）。

只有标准库：`urllib` + `json`。API key 只读 `DSE_AI_API_KEY`，不落日志、不进仓；
任何异常都转成 `ProviderError`，且错误信息里不带 key。
"""

from __future__ import annotations

import json
import os
import random
import re
import urllib.error
import urllib.request

from .stub import build_pack

_PII_PATTERNS = [
    (re.compile(r"\b1[3-9]\d{9}\b"), "[手机号]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[邮箱]"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "[身份证]"),
]


def sanitize(text: str) -> str:
    """PII 统一清洗：手机号 / 邮箱 / 身份证。provider 层统一做，调用方不必各自实现。"""
    for pattern, replacement in _PII_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class ProviderError(RuntimeError):
    """provider 调用失败（网络/协议/返回为空）。"""


class Provider:
    name = "base"

    def complete(self, system: str, user: str) -> str:
        raise NotImplementedError

    def translate(self, mapping: dict[str, str], locale: str) -> dict[str, str]:
        """默认实现：让模型把 JSON 值翻译成目标语言，只返回 JSON。"""
        import yaml  # 延迟导入，避免模块级依赖

        payload = json.dumps(mapping, ensure_ascii=False)
        raw = self.complete(
            "你是翻译器。只输出 JSON 对象，键不变，值翻译成目标语言，不要解释。",
            f"目标语言: {locale}\n输入: {payload}",
        )
        try:
            data = json.loads(_strip_fence(raw))
        except json.JSONDecodeError as exc:
            raise ProviderError(f"翻译返回不是合法 JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ProviderError("翻译返回不是对象")
        # 保底：缺键回退原文（不静默丢 key）
        for key, value in mapping.items():
            if not isinstance(data.get(key), str):
                data[key] = value
        return {key: str(data[key]) for key in mapping}


class StubProvider(Provider):
    """离线确定性 provider：generate 直接吐结构合法的包；translate 加 locale 前缀。"""

    name = "stub"

    def __init__(self, spec: dict):
        self.spec = spec

    def complete(self, system: str, user: str) -> str:
        import yaml

        return yaml.safe_dump(build_pack(self.spec), allow_unicode=True, sort_keys=False, width=120)

    def translate(self, mapping: dict[str, str], locale: str) -> dict[str, str]:
        return {key: f"[{locale}] {value}" for key, value in mapping.items()}


class StubNarrativeProvider(Provider):
    """离线叙事 provider：同一 seed + 同一 prompt 永远同一段文本（流转与缓存测试用）。"""

    name = "stub"

    def __init__(self, seed: int = 42):
        self.seed = seed
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        rng = random.Random(f"{self.seed}:{user}")
        openings = [
            "雾在脚边慢慢合拢。",
            "远处有什么东西轻轻响了一下。",
            "火光晃了晃，墙上的影子多出一道。",
        ]
        return f"{rng.choice(openings)}（离线叙事 seed={self.seed}，第 {self.calls} 次）"


class OpenAICompatProvider(Provider):
    """OpenAI 兼容 `/v1/chat/completions`（也适用于本地 llama.cpp / vLLM / peasy-ai serve）。"""

    name = "openai_compat"

    def __init__(self, base_url: str, model: str, api_key: str | None = None, timeout: float = 90.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self.timeout = timeout

    def complete(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.7,
            "stream": False,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        if self._api_key:
            request.add_header("Authorization", f"Bearer {self._api_key}")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            return str(data["choices"][0]["message"]["content"] or "")
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as exc:
            raise ProviderError(f"provider 调用失败: {type(exc).__name__}: {exc}") from exc


def _strip_fence(text: str) -> str:
    """剥掉 ```yaml / ```json 代码块围栏（LLM 常见输出习惯）。"""
    body = text.strip()
    if body.startswith("```"):
        lines = body.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            lines = lines[1:-1]
        else:
            lines = lines[1:]
        body = "\n".join(lines).strip()
    return body


def get_provider(spec: dict, name: str | None = None) -> Provider:
    """选择 provider：stub / openai / local / auto（缺省 auto）。"""
    choice = (name or os.environ.get("DSE_AI_PROVIDER") or "auto").strip().lower()
    base_url = os.environ.get("DSE_AI_BASE_URL", "").strip()
    model = os.environ.get("DSE_AI_MODEL", "").strip() or "dse-ai"
    api_key = os.environ.get("DSE_AI_API_KEY") or None
    try:
        timeout = float(os.environ.get("DSE_AI_TIMEOUT") or 90)
    except ValueError:
        timeout = 90.0

    if choice == "stub":
        return StubProvider(spec)
    if choice == "auto":
        return OpenAICompatProvider(base_url, model, api_key, timeout) if base_url else StubProvider(spec)
    if choice in ("openai", "openai_compat", "local"):
        if not base_url:
            raise ProviderError(
                "使用 openai/local provider 需要设置 DSE_AI_BASE_URL"
                "（例：http://127.0.0.1:8010/v1；无网环境用 --provider stub）"
            )
        return OpenAICompatProvider(base_url, model, api_key, timeout)
    raise ProviderError(f"未知 provider: {choice}（可用: stub / openai / local / auto）")
