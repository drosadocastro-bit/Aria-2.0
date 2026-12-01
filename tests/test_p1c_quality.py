import asyncio
import traceback
import unittest
from tests.fixture_binding import WiredFixtureCase
from io import StringIO
from unittest.mock import AsyncMock

from aria.__main__ import terminal
from aria.brain.openai import OpenAIResponses
from aria.brain.types import ErrorCode, Message, ProviderError, Request
from aria.core.config import Capabilities, ProviderName
from aria.core.runtime import Runtime

SETTINGS = Capabilities(ProviderName.OPENAI, True)


class QualityTests(WiredFixtureCase):
    async def test_transport_error_inside_live_handler(self):
        key, wire = AsyncMock(), AsyncMock()
        marker = "fixture-test-bearer"
        key.read.return_value = marker
        wire.post.side_effect = OSError(marker)
        adapter = self.fixture_adapter(SETTINGS, key, wire)
        try:
            await adapter.converse(Request("ARIA", (Message("user", "fixture"),)))
        except ProviderError as err:
            self.assertEqual(err.code, ErrorCode.FAILURE)
            self.assertIsNone(err.__cause__)
            self.assertIsNone(err.__context__)
            public = err.__traceback__.tb_next
            self.assertIsNotNone(public)
            frames = list(traceback.walk_tb(public))
            self.assertTrue(any(f.f_globals.get("__name__") == "aria.brain.openai" for f, _ in frames))
            self.assertNotIn("_attempt", [f.f_code.co_name for f, _ in frames])
            self.assertNotIn(marker, "".join(traceback.TracebackException(
                type(err), err, public, capture_locals=True).format()))
        else:
            self.fail("Expected the one transport failure")
        wire.post.assert_awaited_once()

    async def test_terminal_displays_provider_command_without_acting(self):
        key, wire = AsyncMock(), AsyncMock()
        key.read.return_value = "quality-test-marker"
        wire.post.return_value = {"model": "gpt-6-luna", "status": "completed", "output": [
            {"role":"assistant", "status":"completed", "type":"message",
             "content":[{"type":"output_text", "text":"/memory session"}]}]}
        runtime = self.fixture_runtime(SETTINGS, credentials=key, transport=wire)
        sink = StringIO()
        await terminal(runtime, StringIO("provider turn\n/status\n/quit\n"), sink)
        self.assertIn("> /memory session\n", sink.getvalue())
        self.assertIn("memory OFF\n", sink.getvalue())
        self.assertNotIn("memory SESSION\n", sink.getvalue())
        wire.post.assert_awaited_once()
