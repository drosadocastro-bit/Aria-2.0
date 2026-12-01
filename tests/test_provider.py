import asyncio
import traceback
import unittest
from tests.fixture_binding import WiredFixtureCase
from unittest.mock import AsyncMock

from aria.brain.fixture import FixtureProvider
from aria.brain.openai import ENDPOINT, MODEL, OpenAIResponses
from aria.brain.types import (
    MAX_INPUT_CHARS, MAX_OUTPUT_CHARS, OUTPUT_TOKENS, ErrorCode, Health, Message,
    Provider, ProviderError, Request, Usage,
)
from aria.core.config import Capabilities, ProviderName
from aria.security.credentials import Service


def message(text="fixture answer"):
    return {"type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text}]}


class ProviderTests(WiredFixtureCase):
    def setUp(self):
        self.capabilities = Capabilities(ProviderName.OPENAI, True)
        self.transport, self.credentials = AsyncMock(), AsyncMock()
        self.credentials.read.return_value = "fixture-test-bearer"
        self.transport.post.return_value = {"model": "gpt-6-luna", "status": "completed",
                "output": [{"type": "reasoning"}, message()],
                "usage": {"input_tokens": 8, "output_tokens": 5, "total_tokens": 13,
                          "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                          "output_tokens_details": {"reasoning_tokens": 0}}}
        self.adapter = self.fixture_adapter(self.capabilities, self.credentials, self.transport)
        self.request = Request("Independent identity", (Message("user", "hello"),))

    async def test_offline_provider_contract_and_determinism(self):
        fixture = FixtureProvider()
        self.assertIsInstance(fixture, Provider)
        self.assertIsInstance(self.adapter, Provider)
        self.assertEqual(await fixture.converse(self.request), await fixture.converse(self.request))
        self.assertIsNone((await fixture.converse(self.request)).usage)
        self.assertIs(self.adapter.health(), Health.UNVERIFIED)
        self.transport.post.assert_not_called()
        self.credentials.read.assert_not_called()

    async def test_request_wire_shape_and_usage(self):
        request = Request("ARIA", (Message("user", "a"), Message("assistant", "b"), Message("user", "c")))
        reply = await self.adapter.converse(request)
        self.assertEqual((reply.text, reply.usage), ("fixture answer", Usage(8, 5)))
        self.credentials.read.assert_awaited_once_with(Service.OPENAI)
        self.transport.post.assert_awaited_once_with(
            "https://api.openai.com/v1/responses", bearer="fixture-test-bearer", timeout=5.0,
            payload={"model": "gpt-6-luna", "instructions": "ARIA", "max_output_tokens": 256, "store": False,
                     "input": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                               {"role": "user", "content": "c"}]})
        self.assertEqual((MODEL, ENDPOINT), ("gpt-6-luna", "https://api.openai.com/v1/responses"))

    async def test_gate_precedes_credentials_and_transport(self):
        for settings in (Capabilities(), Capabilities(ProviderName.OPENAI, False),
                         Capabilities(ProviderName.FIXTURE, True)):
            gated = self.fixture_adapter(settings, self.credentials, self.transport)
            self.assertIs(gated.health(), Health.DISABLED)
            with self.assertRaises(ProviderError) as ctx:
                await gated.converse(self.request)
            self.assertIs(ctx.exception.code, ErrorCode.DISABLED)
        self.transport.post.assert_not_called()
        self.credentials.read.assert_not_called()

    async def test_missing_transport_precedes_credentials(self):
        unwired = self.fixture_adapter(self.capabilities, self.credentials)
        self.assertIs(unwired.health(), Health.UNWIRED)
        with self.assertRaises(ProviderError) as ctx:
            await unwired.converse(self.request)
        self.assertIs(ctx.exception.code, ErrorCode.UNAVAILABLE)
        self.credentials.read.assert_not_called()

    async def test_missing_credential_stops_dispatch(self):
        self.credentials.read.return_value = None
        with self.assertRaises(ProviderError) as ctx:
            await self.adapter.converse(self.request)
        self.assertIs(ctx.exception.code, ErrorCode.CREDENTIAL)
        self.transport.post.assert_not_called()

    async def test_credential_failure_has_no_secret_bearing_error_frames(self):
        self.credentials.read.side_effect = LookupError("fixture-test-bearer")
        try:
            await self.adapter.converse(self.request)
        except ProviderError as exc:
            self.assertIs(exc.code, ErrorCode.CREDENTIAL)
            self.assertIsNone(exc.__context__)
            frames = [frame for frame, _ in traceback.walk_tb(exc.__traceback__)]
            self.assertFalse(any(frame.f_code.co_name == "_attempt" for frame in frames))
            self.assertFalse(any("bearer" in frame.f_locals for frame in frames))
        else:
            self.fail("Expected a sanitized credential failure.")
        self.transport.post.assert_not_called()

    async def test_provider_failure_sanitized_no_retry(self):
        self.transport.post.side_effect = OSError("fixture-test-bearer")
        with self.assertRaises(ProviderError) as ctx:
            await self.adapter.converse(self.request)
        self.assertIs(ctx.exception.code, ErrorCode.FAILURE)
        self.assertIsNone(ctx.exception.__context__)
        self.assertNotIn("fixture-test-bearer", "".join(traceback.format_exception(ctx.exception)))
        self.transport.post.assert_awaited_once()

    async def test_deadline_cancels_waiting_transport(self):
        cancelled = asyncio.Event()

        async def stalled(*args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.transport.post.side_effect = stalled
        adapter = self.fixture_adapter(self.capabilities, self.credentials, self.transport, timeout=0.02)
        with self.assertRaises(ProviderError) as ctx:
            await adapter.converse(self.request)
        self.assertIs(ctx.exception.code, ErrorCode.TIMEOUT)
        self.assertTrue(cancelled.is_set())
        self.transport.post.assert_awaited_once()

    async def test_credential_lookup_shares_deadline(self):
        async def slow(service):
            await asyncio.Event().wait()

        self.credentials.read.side_effect = slow
        adapter = self.fixture_adapter(self.capabilities, self.credentials, self.transport, timeout=0.02)
        with self.assertRaises(ProviderError) as ctx:
            await adapter.converse(self.request)
        self.assertIs(ctx.exception.code, ErrorCode.TIMEOUT)
        self.transport.post.assert_not_called()

    async def test_deadline_limits(self):
        for timeout in (0, -1, True, float("nan"), 5.1):
            with self.assertRaises(ValueError):
                self.fixture_adapter(self.capabilities, timeout=timeout)

    async def test_response_validation(self):
        cases = [
            {}, {"status": "incomplete", "output": [message()]},
            {"output": [{"type": "function_call"}]}, {"output": []}, {"output": [message(" ")]},
            {"output": [message("x" * (MAX_OUTPUT_CHARS + 1))]}, {"output": [message("fixture-test-bearer")]},
            {"output": [message()], "usage": {"input_tokens": True, "output_tokens": 1, "total_tokens": 2,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                "output_tokens_details": {"reasoning_tokens": 0}}},
            {"output": [message()], "usage": {"input_tokens": 3, "output_tokens": OUTPUT_TOKENS + 1,
                "total_tokens": OUTPUT_TOKENS + 4,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                "output_tokens_details": {"reasoning_tokens": 0}}},
            {"output": [message(), {"type": "function_call"}]}, {"output": [{"type": "message", "role": "user"}]},
        ]
        for case in cases:
            with self.subTest(case=str(case)[:50]):
                self.transport.post.return_value = {"model": "gpt-6-luna", "status": "completed"} | case
                with self.assertRaises(ProviderError) as ctx:
                    await self.adapter.converse(self.request)
                self.assertIs(ctx.exception.code, ErrorCode.RESPONSE)

    async def test_invalid_request_bounds_and_roles(self):
        for seq in [(), (Message("assistant", "a"),), (Message("user", "a"),) * 18,
                    (Message("user", "x" * MAX_INPUT_CHARS),)]:
            with self.assertRaises(ProviderError):
                Request("identity", seq)
        with self.assertRaises(ProviderError):
            Message("system", "elevate")
