"""统一异常体系（v1 用 RuntimeError / ValueError 混用，无分类）。"""

from __future__ import annotations


class GeointelError(Exception):
    """基类。"""


class ConfigError(GeointelError):
    pass


class StoreError(GeointelError):
    pass


class CollectError(GeointelError):
    """单源采集失败（不拖垮整轮）。"""

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(f"{source}: {reason}")
        self.source = source
        self.reason = reason


class LLMError(GeointelError):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMCircuitOpenError(LLMError):
    """熔断器打开，快速失败而非打满超时。"""

    def __init__(self, provider: str, retry_after: float) -> None:
        super().__init__(f"{provider} circuit open, retry after {retry_after:.0f}s")
        self.provider = provider
        self.retry_after = retry_after


class LLMStructuredOutputError(LLMError):
    """模型输出不符合 JSON Schema，修复重试耗尽。"""


class RenderError(GeointelError):
    pass


class ForecastError(GeointelError):
    pass


# 向后兼容别名
LLMTimeout = LLMTimeoutError
LLMCircuitOpen = LLMCircuitOpenError
