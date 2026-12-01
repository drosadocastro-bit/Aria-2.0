from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Callable
from typing import Literal, Protocol, runtime_checkable

MAX_INPUT_CHARS = 4096
MAX_OUTPUT_CHARS = 2048
MAX_MESSAGES = 17
OUTPUT_TOKENS = 256
TIMEOUT_SECONDS = 5.0


class ErrorCode(StrEnum):
    INPUT = "invalid_input"
    DISABLED = "cloud_disabled"
    UNAVAILABLE = "unavailable"
    CREDENTIAL = "credential_unavailable"
    TIMEOUT = "timeout"
    FAILURE = "provider_failure"
    RESPONSE = "invalid_response"


class ProviderError(Exception):
    def __init__(self, code: ErrorCode):
        self.code = code
        super().__init__(code.value)


class Health(StrEnum):
    LOCAL_READY = "local_ready"
    DISABLED = "disabled"
    UNWIRED = "unwired"
    UNVERIFIED = "configured_unverified"


@dataclass(frozen=True, slots=True)
class Message:
    role: str
    text: str
    phase: Literal["final_answer"] | None = None

    def __post_init__(self):
        if self.role not in ("user", "assistant") or not isinstance(self.text, str):
            raise ProviderError(ErrorCode.INPUT)
        if len(self.text) > MAX_INPUT_CHARS or not self.text.strip():
            raise ProviderError(ErrorCode.INPUT)
        if self.phase is not None and (self.role != "assistant" or self.phase != "final_answer"):
            raise ProviderError(ErrorCode.INPUT)


@dataclass(frozen=True, slots=True)
class Request:
    instructions: str
    messages: tuple[Message, ...]

    def __post_init__(self):
        if (not isinstance(self.instructions, str) or len(self.instructions) > MAX_INPUT_CHARS
                or not self.instructions.strip() or type(self.messages) is not tuple
                or not 1 <= len(self.messages) <= MAX_MESSAGES):
            raise ProviderError(ErrorCode.INPUT)
        size = len(self.instructions)
        for index, message in enumerate(self.messages):
            if not isinstance(message, Message) or message.role != ("user", "assistant")[index % 2]:
                raise ProviderError(ErrorCode.INPUT)
            size += len(message.text)
        if size > MAX_INPUT_CHARS or self.messages[-1].role != "user":
            raise ProviderError(ErrorCode.INPUT)


RequestSource = Request | Callable[[], Request | None]


def dispatch_request(source: RequestSource) -> Request | None:
    """Resolve current authority at transport handoff. None revokes dispatch."""
    return source() if callable(source) else source


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int

    def __post_init__(self):
        if any(type(n) is not int or n < 0 for n in (self.input_tokens, self.output_tokens)):
            raise ProviderError(ErrorCode.RESPONSE)
        if self.output_tokens > OUTPUT_TOKENS:
            raise ProviderError(ErrorCode.RESPONSE)


@dataclass(frozen=True, slots=True)
class Reply:
    text: str
    usage: Usage | None = None
    phase: Literal["final_answer"] | None = None

    def __post_init__(self):
        if not isinstance(self.text, str) or len(self.text) > MAX_OUTPUT_CHARS or not self.text.strip():
            raise ProviderError(ErrorCode.RESPONSE)
        if self.usage is not None and not isinstance(self.usage, Usage):
            raise ProviderError(ErrorCode.RESPONSE)
        if self.phase not in (None, "final_answer"):
            raise ProviderError(ErrorCode.RESPONSE)


@runtime_checkable
class Provider(Protocol):
    def health(self) -> Health: ...
    async def converse(self, request: RequestSource) -> Reply: ...
