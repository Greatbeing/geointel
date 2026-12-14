"""LLM Provider 抽象（v1 只有硬编码网关，v2 可插拔）。

协议：completion(messages, model, timeout) -> (text, usage)
内置：
- MagpieProvider：本机网关 http://127.0.0.1:3425（v1 默认）
- OpenAIChatProvider：任何 OpenAI 兼容端点（DeepSeek/OpenAI/vLLM/Ollama）
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from geointel.core.config import Settings
from geointel.core.errors import LLMError, LLMTimeoutError


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model: str

    def completion(
        self, messages: list[dict[str, str]], timeout: int = 420
    ) -> tuple[str, Usage]: ...


class _HttpProvider:
    name = "http"

    def __init__(
        self, base_url: str, api_key: str = "", model: str = "", timeout: int = 420
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def _post(self, path: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
                return body
        except urllib.error.HTTPError as exc:  # 4xx/5xx
            # 变量名别复用 body：上面那个 body 是 dict，这里会变成 str，
            # 同一个函数里同一种名字装两种东西，读代码的人要停下来想一遍。
            detail = exc.read()[:500].decode("utf-8", "ignore")
            raise LLMError(f"{self.name} HTTP {exc.code}: {detail}") from exc
        except TimeoutError as exc:
            raise LLMTimeoutError(f"{self.name} timeout after {timeout}s") from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"{self.name} unreachable: {exc.reason}") from exc

    def completion(self, messages: list[dict[str, str]], timeout: int = 420) -> tuple[str, Usage]:
        raise NotImplementedError


class MagpieProvider(_HttpProvider):
    """本机 magpie 网关：POST /v1/chat，返回 {text, model, usage}。"""

    name = "magpie"

    def __init__(self, base_url: str, model: str = "", timeout: int = 420) -> None:
        super().__init__(base_url, "", model, timeout)

    def completion(self, messages: list[dict[str, str]], timeout: int = 420) -> tuple[str, Usage]:
        payload: dict[str, Any] = {"messages": messages}
        if self.model:
            payload["model"] = self.model
        data = self._post("/v1/chat", payload, timeout or self.timeout)
        text = data.get("text") or (data.get("choices") or [{}])[0].get("message", {}).get(
            "content", ""
        )
        u = data.get("usage") or {}
        return str(text), Usage(int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)))


class OpenAIChatProvider(_HttpProvider):
    """OpenAI 兼容 /chat/completions。"""

    name = "openai-compatible"

    def completion(self, messages: list[dict[str, str]], timeout: int = 420) -> tuple[str, Usage]:
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        data = self._post("/chat/completions", payload, timeout or self.timeout)
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"{self.name}: empty choices")
        text = choices[0].get("message", {}).get("content", "")
        u = data.get("usage") or {}
        return str(text), Usage(int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)))


def build_providers(settings: Settings) -> list[LLMProvider]:
    """按配置组装 provider 链：先网关，再回退。"""
    chain: list[LLMProvider] = []
    if settings.llm_gateway:
        chain.append(MagpieProvider(settings.llm_gateway, settings.llm_model, settings.llm_timeout))
    if settings.llm_fallback_enabled:
        chain.append(
            OpenAIChatProvider(
                settings.llm_base_url,
                settings.llm_api_key,
                settings.llm_model,
                settings.llm_timeout,
            )
        )
    return chain


class FakeProvider:
    """测试用：脚本化响应。"""

    name = "fake"
    model = "fake-1"

    def __init__(self, responses: list[str] | str, fail_times: int = 0) -> None:
        self.responses = [responses] if isinstance(responses, str) else list(responses)
        self.calls: list[list[dict[str, str]]] = []
        self.fail_times = fail_times

    def completion(self, messages: list[dict[str, str]], timeout: int = 420) -> tuple[str, Usage]:
        self.calls.append(messages)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise LLMError("scripted failure")
        idx = min(len(self.calls) - 1, len(self.responses) - 1)
        return self.responses[idx], Usage(10, 20)
