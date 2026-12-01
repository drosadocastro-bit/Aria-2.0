"""Exercise response selection, including what actually goes on the next request."""
import unittest
from tests.fixture_binding import WiredFixtureCase
from unittest.mock import AsyncMock

from aria.brain.types import ErrorCode, ProviderError
from aria.core.config import Capabilities, MemoryMode, ProviderName
from aria.core.runtime import Runtime


def part(text):
    return {"type": "output_text", "text": text, "annotations": []}


def message(text="answer", **fields):
    return {"id": "msg_fixture", "type": "message", "role": "assistant", "status": "completed",
            "content": [part(text)]} | fields


def envelope(*items, **fields):
    return {"object": "response", "id": "resp_fixture", "model": "gpt-6-luna",
            "status": "completed", "error": None, "incomplete_details": None, "output": list(items)} | fields


class ResponseIntegrityTests(WiredFixtureCase):
    def setUp(self):
        keys = AsyncMock()
        keys.read.return_value = "fixture-key"
        self.transport = AsyncMock()
        self.rt = self.fixture_runtime(Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION),
                          credentials=keys, transport=self.transport)
        self.rt.start()
        self.addCleanup(self.rt.close)

    async def rejected(self, bodies):
        discrepancies = []
        for name, body in bodies:
            self.rt.set_memory(MemoryMode.OFF)
            self.rt.set_memory(MemoryMode.SESSION)
            self.transport.post.return_value = body
            try:
                await self.rt.converse("unsuccessful")
            except ProviderError as exc:
                self.assertIs(exc.code, ErrorCode.RESPONSE)
            else:
                discrepancies.append((name, "accepted"))
            self.transport.post.return_value = envelope(message())
            await self.rt.converse("probe")
            sent = self.transport.post.await_args.kwargs["payload"]["input"]
            if sent != [{"role": "user", "content": "probe"}]:
                discrepancies.append((name, "retained"))
        self.assertEqual(discrepancies, [])

    async def test_only_terminal_success(self):
        cases = [(str(s), envelope(message(), status=s)) for s in
                 ("incomplete", "failed", "cancelled", "queued", "in_progress", "unknown", None)]
        missing = envelope(message())
        del missing["status"]
        await self.rejected(cases + [("missing", missing)])

    async def test_error_and_incomplete_details(self):
        await self.rejected([(name, envelope(message(), **{name: value}))
                             for name in ("error", "incomplete_details") for value in ({}, {"reason": "fixture"}, False)])

    async def test_message_status_required_and_consistent(self):
        missing = message()
        del missing["status"]
        await self.rejected([("missing", envelope(missing))] +
                            [(str(s), envelope(message(status=s))) for s in ("incomplete","in_progress","future",None)])

    async def test_refusal_tools_and_unsupported_output_fail_whole_exchange(self):
        refused = {"type": "refusal", "refusal": "fixture"}
        await self.rejected([
            ("refusal", envelope(message(content=[refused]))),
            ("mixed refusal", envelope(message(content=[part("first"), refused]))),
            ("refused commentary", envelope(message(phase="commentary",content=[refused]),message(phase="final_answer"))),
            ("tool", envelope(message(), {"type": "function_call", "name": "fixture.noop"})),
            ("unknown", envelope(message(), {"type": "future_item"})),
            ("reasoning only", envelope({"type": "reasoning"})),
            ("incomplete reasoning", envelope({"type": "reasoning","status": "incomplete"}, message())),
            ("malformed text", envelope(message(content=[{"type": "output_text", "text": 1}]))),
            ("wrong object", envelope(message(), object="other")),
        ])

    async def test_commentary_reasoning_final_parts_and_followup(self):
        self.transport.post.return_value = envelope(
            {"type": "reasoning","summary": [{"type": "summary_text","text": "internal"}]},
            message("progress", phase="commentary"), message(phase="final_answer",content=[part("one "),part("two")]))
        reply = await self.rt.converse("first")
        self.assertEqual(reply.text, "one two")
        self.transport.post.return_value = envelope(message())
        await self.rt.converse("next")
        self.assertEqual(self.transport.post.await_args.kwargs["payload"]["input"], [
            {"role": "user","content": "first"},
            {"role": "assistant","content": "one two","phase": "final_answer"},
            {"role": "user","content": "next"}])

    async def test_ambiguous_and_missing_final(self):
        await self.rejected([("commentary only", envelope(message(phase="commentary"))),
                             ("unknown phase", envelope(message(phase="draft"))),
                             ("two unphased", envelope(message(),message())),
                             ("mixed unlabelled", envelope(message(phase="commentary"),message())),
                             ("empty final", envelope(message("progress",phase="commentary"),message(" ",phase="final_answer")))])

    async def test_explicit_final_items_keep_provider_order(self):
        self.transport.post.return_value = envelope(message("first ",phase="final_answer"),
                                                    message("second",phase="final_answer"))
        self.assertEqual((await self.rt.converse("q")).text,"first second")

    async def test_single_unphased_or_null_phase_remains_valid(self):
        for item in (message("classic"), message("classic",phase=None)):
            self.transport.post.return_value = envelope(item)
            self.assertEqual((await self.rt.converse("q")).text,"classic")
