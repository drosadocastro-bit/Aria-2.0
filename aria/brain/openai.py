"""Responses request/response boundary. Bootstrap supplies no network transport."""

import asyncio
from typing import Protocol

from aria.brain.types import (
    MAX_OUTPUT_CHARS, OUTPUT_TOKENS, TIMEOUT_SECONDS, ErrorCode, Health,
    ProviderError, Reply, Request, RequestSource, Usage, dispatch_request,
)
from aria.core.config import Capabilities, ProviderName
from aria.security.credentials import CredentialProvider, Service

MODEL = "gpt-6-luna"
ENDPOINT = "https://api.openai.com/v1/responses"


class ResponsesTransport(Protocol):
    async def post(self, url: str, *, bearer: str, payload: dict, timeout: float) -> dict:
        """Issue one bounded POST. Implementations must cooperate with cancellation."""
        ...


def _decode(body: dict) -> Reply:
    if (not isinstance(body, dict) or body.get("object", "response") != "response"
            or body.get("status") != "completed" or body.get("error") is not None
            or body.get("incomplete_details") is not None):
        raise ProviderError(ErrorCode.RESPONSE)
    output = body.get("output")
    if not isinstance(output, list) or not 1 <= len(output) <= 16:
        raise ProviderError(ErrorCode.RESPONSE)
    final_parts = []
    phases = []
    size = 0
    for item in output:
        if not isinstance(item, dict):
            raise ProviderError(ErrorCode.RESPONSE)
        if item.get("type") == "reasoning":
            if item.get("status", "completed") != "completed":
                raise ProviderError(ErrorCode.RESPONSE)
            continue
        if (item.get("type") != "message" or item.get("role") != "assistant"
                or item.get("status") != "completed"):
            raise ProviderError(ErrorCode.RESPONSE)
        phase = item.get("phase")
        if phase not in (None, "commentary", "final_answer"):
            raise ProviderError(ErrorCode.RESPONSE)
        phases.append(phase)
        content = item.get("content")
        if not isinstance(content, list) or not 1 <= len(content) <= 16:
            raise ProviderError(ErrorCode.RESPONSE)
        for part in content:
            if not isinstance(part, dict):
                raise ProviderError(ErrorCode.RESPONSE)
            if part.get("type") == "refusal":
                # The bootstrap has no user-visible refusal outcome or refusal history.
                raise ProviderError(ErrorCode.RESPONSE)
            if part.get("type") != "output_text":
                raise ProviderError(ErrorCode.RESPONSE)
            value = part.get("text")
            if not isinstance(value, str) or len(value) > MAX_OUTPUT_CHARS - size:
                raise ProviderError(ErrorCode.RESPONSE)
            size += len(value)
            if phase != "commentary":
                final_parts.append(value)
    if not final_parts or (None in phases and len(phases) != 1):
        raise ProviderError(ErrorCode.RESPONSE)
    counts = body.get("usage")
    usage = None
    if counts is not None:
        if not isinstance(counts, dict):
            raise ProviderError(ErrorCode.RESPONSE)
        usage = Usage(counts.get("input_tokens"), counts.get("output_tokens"))
    return Reply("".join(final_parts), usage, "final_answer" if "final_answer" in phases else None)


def _payload(request: Request) -> dict:
    messages = []
    for message in request.messages:
        item = {"role": message.role, "content": message.text}
        if message.phase is not None:
            item["phase"] = message.phase
        messages.append(item)
    return {"model": MODEL, "instructions": request.instructions, "input": messages,
            "max_output_tokens": OUTPUT_TOKENS, "store": False}


class OpenAIResponses:
    def __init__(self, capabilities: Capabilities, credentials: CredentialProvider | None = None,
                 transport: ResponsesTransport | None = None, *, timeout: float = TIMEOUT_SECONDS):
        if type(timeout) not in (float, int) or not 0 < timeout <= TIMEOUT_SECONDS:
            raise ValueError("Invalid deadline.")
        self._enabled = capabilities.provider is ProviderName.OPENAI and capabilities.cloud_authorized is True
        self._credentials = credentials
        self._transport = transport
        self._timeout = timeout

    def health(self) -> Health:
        if not self._enabled:
            return Health.DISABLED
        if self._credentials is None or self._transport is None:
            return Health.UNWIRED
        return Health.UNVERIFIED

    async def converse(self, request: RequestSource) -> Reply:
        if not self._enabled:
            raise ProviderError(ErrorCode.DISABLED)
        if self._credentials is None or self._transport is None:
            raise ProviderError(ErrorCode.UNAVAILABLE)
        result = await self._attempt(request)
        if isinstance(result, ErrorCode):
            raise ProviderError(result)
        return result

    async def _attempt(self, request: RequestSource) -> Reply | ErrorCode:
        # Secret-bearing locals must leave scope before raising a public error.
        failure = ErrorCode.CREDENTIAL
        try:
            async with asyncio.timeout(self._timeout):
                bearer = await self._credentials.read(Service.OPENAI)
                if isinstance(bearer, str) and bearer.strip():
                    failure = ErrorCode.FAILURE
                    current = dispatch_request(request)
                    if current is None:
                        return ErrorCode.UNAVAILABLE
                    body = await self._transport.post(ENDPOINT, bearer=bearer, payload=_payload(current),
                                                      timeout=self._timeout)
                    failure = ErrorCode.RESPONSE
                    reply = _decode(body)
                    if bearer not in reply.text:
                        return reply
        except TimeoutError:
            failure = ErrorCode.TIMEOUT
        except Exception:
            # Untrusted backend exceptions can contain authorization headers or user content.
            pass
        return failure
