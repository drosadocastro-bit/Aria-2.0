"""Responses request/response boundary. Bootstrap supplies no network transport."""

import asyncio
from contextlib import nullcontext
from dataclasses import replace
from typing import Protocol

from aria.brain.accounting import LUNA_CONTEXT_TOKENS, OfflineBudget
from aria.brain.replay import ENDPOINT, ReplayExchange
from aria.brain.tool_usage import ToolCharge, tool_charge
from aria.governance.budget import BudgetLedger, Execution, Grant
from aria.brain.types import (
    MAX_OUTPUT_CHARS, OUTPUT_TOKENS, TIMEOUT_SECONDS, AccountingEvidence, ErrorCode, Health,
    ProviderError, Reply, Request, RequestSource, Usage, dispatch_request,
)
from aria.core.config import Capabilities, ProviderName
from aria.security.credentials import CredentialProvider, Service

MODEL = "gpt-6-luna"
PERMITTED_RESPONSE_MODELS = frozenset({MODEL})


class ResponsesTransport(Protocol):
    async def post(self, url: str, *, bearer: str, payload: dict, timeout: float) -> dict:
        """Issue one bounded POST. Implementations must cooperate with cancellation."""
        ...


def _usage(counts: object) -> Usage | None:
    if counts is None:
        return None
    if not isinstance(counts, dict) or counts.keys() != {
            "input_tokens", "output_tokens", "total_tokens", "input_tokens_details", "output_tokens_details"}:
        raise ProviderError(ErrorCode.RESPONSE)
    inputs = counts.get("input_tokens_details")
    outputs = counts.get("output_tokens_details")
    if (not isinstance(inputs, dict) or not isinstance(outputs, dict)
            or inputs.keys() - {"cached_tokens", "cache_write_tokens", "cache_write_tokens_details"}
            or outputs.keys() != {"reasoning_tokens"}):
        raise ProviderError(ErrorCode.RESPONSE)
    ttl_30m = ttl_12h = None
    if "cache_write_tokens_details" in inputs:
        split = inputs["cache_write_tokens_details"]
        if not isinstance(split, dict) or split.keys() != {"ttl_30m_tokens", "ttl_12h_tokens"}:
            raise ProviderError(ErrorCode.RESPONSE)
        ttl_30m, ttl_12h = split.get("ttl_30m_tokens"), split.get("ttl_12h_tokens")
        if ttl_30m is None or ttl_12h is None:
            raise ProviderError(ErrorCode.RESPONSE)
    usage = Usage(counts.get("input_tokens"), counts.get("output_tokens"),
                  inputs.get("cached_tokens"), inputs.get("cache_write_tokens"),
                  outputs.get("reasoning_tokens"), ttl_30m, ttl_12h)
    total = counts.get("total_tokens")
    if type(total) is not int or total != usage.total_tokens or usage.total_tokens > LUNA_CONTEXT_TOKENS:
        raise ProviderError(ErrorCode.RESPONSE)
    return usage


def _plain_text_provenance(output: list) -> bool:
    """Reduce annotations across the bounded output tree to one local pricing fact."""
    pending = list(output)
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if "annotations" in value and value["annotations"] != []:
                return False
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return True


def _decode(body: dict) -> tuple[Reply, bool]:
    if (not isinstance(body, dict) or body.get("object", "response") != "response"
            or body.get("status") != "completed" or body.get("error") is not None
            or body.get("incomplete_details") is not None):
        raise ProviderError(ErrorCode.RESPONSE)
    reported_model = body.get("model")
    if type(reported_model) is not str or reported_model not in PERMITTED_RESPONSE_MODELS:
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
    reply = Reply("".join(final_parts), _usage(body.get("usage")),
                  "final_answer" if "final_answer" in phases else None, MODEL, reported_model)
    return reply, _plain_text_provenance(output)


def _recognized_tool_reference(reference: object, *, restricted: bool) -> bool:
    """Match inert Responses tool selectors from the pinned schema."""
    match reference:
        case {"type": "function" | "custom", "name": str(name)}:
            return bool(name.strip())
        case {"type": "mcp", "server_label": str(label)}:
            name = reference.get("name")
            return bool(label.strip()) and (name is None or isinstance(name, str) and bool(name.strip()))
        case {"type": "file_search" | "web_search_preview" | "computer" | "computer_use_preview"
                       | "computer_use" | "web_search_preview_2025_03_11" | "image_generation" | "code_interpreter"}:
            return True
        case {"type": "shell" | "apply_patch"}:
            return restricted
    return False


def _requires_tool(choice: object) -> bool:
    if choice == "required" or _recognized_tool_reference(choice, restricted=False):
        return True
    match choice:
        case {"type": "allowed_tools", "mode": "required", "tools": list(tools)} if tools:
            return all(_recognized_tool_reference(tool, restricted=True) for tool in tools)
    return False


def _settlement_evidence(request: Request, reply: Reply, body: dict, *,
                         submitted_output_limit: int, plain_text_provenance: bool) -> AccountingEvidence:
    """Classify validated evidence before either funded consumer releases a reserve."""
    activity = tool_charge(body.get("tool_usage"))
    choice = body.get("tool_choice", "auto")
    returned_limit = body.get("max_output_tokens")
    numeric_limit = type(returned_limit) is int and returned_limit >= 0
    submitted_valid = type(submitted_output_limit) is int and submitted_output_limit >= 0

    # _decode has already proved that the final answer contains nonblank visible text.
    if (_requires_tool(choice) or submitted_valid and submitted_output_limit == 0
            or numeric_limit and returned_limit == 0):
        return AccountingEvidence.CONTRADICTORY

    usage = reply.usage
    if usage is not None:
        if (request.messages and usage.input_tokens == 0
                or usage.output_tokens == usage.reasoning_tokens
                or submitted_valid and usage.output_tokens > submitted_output_limit
                or numeric_limit and usage.output_tokens > returned_limit):
            return AccountingEvidence.CONTRADICTORY

    tools = body.get("tools")
    if (plain_text_provenance and choice in ("none", "auto")
            and submitted_valid and (returned_limit is None or numeric_limit)
            and usage is not None and body.get("service_tier") == "default"
            and type(tools) is list and not tools
            and "access_programs" in body and body["access_programs"] is None
            and activity is ToolCharge.ZERO):
        return AccountingEvidence.ELIGIBLE
    return AccountingEvidence.INSUFFICIENT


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
                 transport: ResponsesTransport | None = None, *, timeout: float = TIMEOUT_SECONDS,
                 budget: OfflineBudget | None = None, execution: Execution | None = None):
        if type(timeout) not in (float, int) or not 0 < timeout <= TIMEOUT_SECONDS:
            raise ValueError("Invalid deadline.")
        self._enabled = capabilities.provider is ProviderName.OPENAI and capabilities.cloud_authorized is True
        self._credentials = credentials
        self._transport = transport
        self._timeout = timeout
        self._budget = budget
        self._execution = execution

    def health(self) -> Health:
        if not self._enabled:
            return Health.DISABLED
        if self._credentials is None or self._transport is None:
            return Health.UNWIRED
        return Health.UNVERIFIED if self._offline_pair() else Health.UNWIRED

    def _offline_pair(self):
        return type(self._transport) is ReplayExchange and self._credentials is self._transport

    async def converse(self, request: RequestSource) -> Reply:
        if not self._enabled:
            raise ProviderError(ErrorCode.DISABLED)
        if self._credentials is None or self._transport is None:
            raise ProviderError(ErrorCode.UNAVAILABLE)
        if not self._offline_pair():
            # Any future network registration must pass this authority gate. No live backend is registered.
            if self._execution is None:
                raise ProviderError(ErrorCode.BUDGET)
            raise ProviderError(ErrorCode.UNAVAILABLE)
        if self._execution is not None:
            if (type(self._execution) is not Execution or type(self._execution.ledger) is not BudgetLedger
                    or type(self._execution.grant) is not Grant or self._budget is not None):
                raise ProviderError(ErrorCode.BUDGET)
        if self._budget is not None and type(self._budget) is not OfflineBudget:
            raise ProviderError(ErrorCode.BUDGET)
        result = await self._attempt(request)
        if result is None:
            # Reissue cancellation after the credential and backend exception frames have unwound.
            raise asyncio.CancelledError()
        if isinstance(result, ErrorCode):
            raise ProviderError(result)
        return result

    async def _attempt(self, request: RequestSource) -> Reply | ErrorCode | None:
        # Secret-bearing locals must leave scope before raising a public error.
        failure = ErrorCode.CREDENTIAL
        bearer = None
        execution = self._execution
        reserved = dispatched = False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout

        def check_deadline():
            if loop.time() >= deadline:
                raise TimeoutError

        try:
            async with asyncio.timeout_at(deadline):
                if execution is not None:
                    failure = ErrorCode.BUDGET
                    execution.ledger.reserve(execution.grant)
                    reserved = True
                    check_deadline()
                failure = ErrorCode.CREDENTIAL
                bearer = await self._credentials.read(Service.OPENAI)
                if not isinstance(bearer, str) or not bearer.strip():
                    return ErrorCode.CREDENTIAL
                failure = ErrorCode.FAILURE
                check_deadline()
                current = dispatch_request(request)
                if current is None:
                    return ErrorCode.UNAVAILABLE
                payload = _payload(current)
                submitted_output_limit = payload["max_output_tokens"]
                reservation = self._budget.reservation() if self._budget is not None else nullcontext()
                with reservation as receipt:
                    if self._budget is not None and receipt is None:
                        return ErrorCode.BUDGET
                    if execution is not None:
                        failure = ErrorCode.BUDGET
                        check_deadline()
                        execution.ledger.handoff(execution.grant)
                        dispatched = True
                        if loop.time() >= deadline:
                            execution.ledger._void_before_post(execution.grant)
                            raise TimeoutError
                        failure = ErrorCode.FAILURE
                    body = await self._transport.post(ENDPOINT, bearer=bearer, payload=payload,
                                                      timeout=self._timeout)
                    check_deadline()
                    failure = ErrorCode.RESPONSE
                    reply, plain_text_provenance = _decode(body)
                    if bearer in reply.text:
                        return ErrorCode.RESPONSE
                    evidence = _settlement_evidence(
                        current, reply, body, submitted_output_limit=submitted_output_limit,
                        plain_text_provenance=plain_text_provenance,
                    )
                    reply = replace(reply, accounting=evidence)
                    check_deadline()
                    if execution is not None:
                        failure = ErrorCode.BUDGET
                        if evidence is AccountingEvidence.ELIGIBLE:
                            execution.ledger._settle(execution.grant, reply)
                        else:
                            execution.ledger._record_hold(execution.grant, evidence)
                    if receipt is not None and evidence is AccountingEvidence.ELIGIBLE:
                        receipt._confirm(reply)
                    if evidence is AccountingEvidence.CONTRADICTORY and (execution is not None or receipt is not None):
                        return ErrorCode.ACCOUNTING
                    return reply
        except asyncio.CancelledError:
            return None
        except TimeoutError:
            failure = ErrorCode.TIMEOUT
        except Exception:
            # Untrusted backend exceptions can contain authorization headers or user content.
            pass
        finally:
            del bearer
            if reserved and not dispatched:
                try:
                    execution.ledger.abandon(execution.grant)
                except ValueError:
                    # An inaccessible store keeps the reservation at its previous value.
                    pass
        return failure
