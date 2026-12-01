"""Memory authority at submission, transport handoff and commit on one event loop."""
import asyncio
import unittest
from tests.fixture_binding import WiredFixtureCase
from unittest.mock import AsyncMock

from aria.brain.types import ProviderError
from aria.core.config import Capabilities, MemoryMode, ProviderName
from aria.core.runtime import Runtime


class Gate:
    def __init__(self):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def wait(self):
        self.entered.set()
        await self.release.wait()


class MemoryAuthorityTests(WiredFixtureCase):
    def setUp(self):
        self.key_gate = None
        self.post_gate = None
        self.connection_fails = False
        self.sent = []
        keys, transport = AsyncMock(), AsyncMock()
        keys.read.side_effect = self.read_key
        transport.post.side_effect = self.post
        self.rt = self.fixture_runtime(Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION),
                          credentials=keys, transport=transport)
        self.rt.start()
        self.addCleanup(self.rt.close)

    async def read_key(self, service):
        if self.key_gate:
            await self.key_gate.wait()
        return "fixture-key"

    async def post(self, url, *, bearer, payload, timeout):
        texts = [item["content"] for item in payload["input"]]
        self.sent.append(texts)
        if self.post_gate:
            await self.post_gate.wait()
        if self.connection_fails:
            raise ConnectionError("fixture")
        return {"model": "gpt-6-luna", "status": "completed", "output": [{"type": "message", "status": "completed",
                "role": "assistant", "content": [{"type": "output_text", "text": "answer " + texts[-1]}]}]}

    async def start_blocked(self, text, gate):
        task = asyncio.create_task(self.rt.converse(text))
        await asyncio.wait_for(gate.entered.wait(), 1)
        return task

    async def queued(self, text):
        entered = asyncio.Event()

        async def run():
            entered.set()
            return await self.rt.converse(text)

        task = asyncio.create_task(run())
        await asyncio.wait_for(entered.wait(), 1)
        return task

    async def test_submission_binds_policy_even_before_coroutine_is_scheduled(self):
        self.rt.set_memory(MemoryMode.OFF)
        pending = self.rt.converse("off at submission")
        self.rt.set_memory(MemoryMode.SESSION)
        await pending
        await self.rt.converse("probe")
        self.assertEqual(self.sent[-1], ["probe"])

    async def test_off_queued_then_session(self):
        self.rt.set_memory(MemoryMode.OFF)
        self.post_gate = Gate()
        first = await self.start_blocked("old", self.post_gate)
        waiting = await self.queued("off marker")
        self.rt.set_memory(MemoryMode.SESSION)
        self.post_gate.release.set()
        await asyncio.gather(first, waiting)
        await self.rt.converse("probe")
        self.assertEqual(self.sent, [["old"], ["off marker"], ["probe"]])

    async def test_multiple_pending_epochs_and_normal_authorized_exchange(self):
        await self.rt.converse("prior")
        self.post_gate = Gate()
        first = await self.start_blocked("in flight", self.post_gate)
        old = await self.queued("old epoch")
        self.rt.set_memory(MemoryMode.OFF)
        off = await self.queued("off epoch")
        self.rt.set_memory(MemoryMode.SESSION)
        fresh = await self.queued("fresh epoch")
        self.post_gate.release.set()
        await asyncio.gather(first, old, off, fresh)
        await self.rt.converse("probe")
        self.assertEqual(self.sent[1], ["prior", "answer prior", "in flight"])
        self.assertEqual(self.sent[2:], [["old epoch"], ["off epoch"], ["fresh epoch"],
                                         ["fresh epoch", "answer fresh epoch", "probe"]])

    async def test_off_during_credential_wait_removes_unsent_history(self):
        await self.rt.converse("cleared")
        self.key_gate = Gate()
        pending = await self.start_blocked("pending", self.key_gate)
        self.rt.set_memory(MemoryMode.OFF)
        self.key_gate.release.set()
        await pending
        self.rt.set_memory(MemoryMode.SESSION)
        await self.rt.converse("probe")
        self.assertEqual(self.sent, [["cleared"], ["pending"], ["probe"]])

    async def test_reopening_during_credential_wait_preserves_clear(self):
        await self.rt.converse("cleared")
        self.key_gate = Gate()
        pending = await self.start_blocked("pending", self.key_gate)
        self.rt.set_memory(MemoryMode.OFF)
        self.rt.set_memory(MemoryMode.SESSION)
        self.key_gate.release.set()
        await pending
        await self.rt.converse("probe")
        self.assertEqual(self.sent[-2:], [["pending"], ["probe"]])

    async def test_clearing_and_completion_in_both_orders(self):
        for clear_first in (False, True):
            with self.subTest(clear_first=clear_first):
                self.post_gate = Gate()
                pending = await self.start_blocked("pending", self.post_gate)
                if clear_first:
                    self.rt.set_memory(MemoryMode.OFF)
                self.post_gate.release.set()
                await pending
                if not clear_first:
                    self.rt.set_memory(MemoryMode.OFF)
                self.rt.set_memory(MemoryMode.SESSION)
                await self.rt.converse("probe")
                self.assertEqual(self.sent[-1], ["probe"])

    async def test_cancelled_and_failed_pairs_excluded(self):
        self.post_gate = Gate()
        pending = await self.start_blocked("cancel me", self.post_gate)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.post_gate = None
        self.connection_fails = True
        with self.assertRaises(ProviderError):
            await self.rt.converse("failed")
        self.connection_fails = False
        await self.rt.converse("probe")
        self.assertEqual(self.sent[-1], ["probe"])
