"""Revision 6 contract controls for the closed, text-only Responses fixture."""
import json
import unittest
from unittest.mock import patch

from aria.brain import openai
from aria.brain.accounting import OfflineBudget, UnitRates
from aria.brain.openai import OpenAIResponses
from aria.brain.replay import ReplayExchange
from tests.test_r4_settlement import CONFIG, REQUEST, base_receipt, outcome

RATES = UnitRates(7, 2, 3, 5, 11)
RESERVE = 7_352_816


def plain():
    return base_receipt((3, 2, 1, 1, 4, 1))


class DecisionPrecedenceTests(unittest.IsolatedAsyncioTestCase):
    async def check_receipt(self, receipt, expected):
        exchange = ReplayExchange(json.dumps(receipt).encode())
        budget = OfflineBudget(limit_units=2 * RESERVE, rates=RATES)
        adapter = OpenAIResponses(CONFIG, exchange, exchange, budget=budget)
        self.assertEqual(await outcome(adapter, REQUEST), expected)
        self.assertEqual((exchange.reads, exchange.posts), (1, 1))
        held, available = (0, 2 * RESERVE - 77) if expected == "eligible" else (RESERVE, RESERVE)
        self.assertEqual((budget.held_units, budget.available_units), (held, available))

    async def test_provenance_preserves_only_affirmatively_plain_text(self):
        for annotations, expected in [([], "eligible"), ([{"type": "container_file_citation"}], "insufficient_evidence"),
                                      ([{"type": "unknown"}], "insufficient_evidence"), (None, "insufficient_evidence"),
                                      ({}, "insufficient_evidence"), ([False], "insufficient_evidence")]:
            with self.subTest(annotations=annotations):
                receipt = plain()
                receipt["output"][0]["content"][0]["annotations"] = annotations
                await self.check_receipt(receipt, expected)
        await self.check_receipt(plain(), "eligible")

    async def test_unpriced_provenance_in_earlier_parts_and_phases(self):
        for phase in ("commentary", "final_answer"):
            with self.subTest(phase=phase):
                receipt = plain()
                receipt["output"][0]["phase"] = "final_answer"
                annotated = {"type": "output_text", "text": "First part", "annotations": [{"type": "file_citation"}]}
                if phase == "commentary":
                    receipt["output"].insert(0, {"type": "message", "role": "assistant", "status": "completed",
                                                 "phase": phase, "content": [annotated]})
                else:
                    receipt["output"][0]["content"].insert(0, annotated)
                await self.check_receipt(receipt, "insufficient_evidence")

    async def test_zero_returned_bound_proves_contradiction_without_usage(self):
        for usage in ("omitted", "null", "present"):
            with self.subTest(usage=usage):
                receipt = plain()
                if usage == "omitted":
                    del receipt["usage"]
                elif usage == "null":
                    receipt["usage"] = None
                receipt["max_output_tokens"] = 0
                await self.check_receipt(receipt, "accounting_integrity")
                receipt["max_output_tokens"] = 8
                await self.check_receipt(receipt, "eligible" if usage == "present" else "insufficient_evidence")

    async def test_zero_submitted_bound_with_incomplete_other_evidence(self):
        receipt = plain()
        receipt.update(max_output_tokens=256, usage=None)
        receipt["output"][0]["content"][0]["annotations"] = None
        build = openai._payload
        with patch.object(openai, "_payload", lambda request: {**build(request), "max_output_tokens": 0}):
            await self.check_receipt(receipt, "accounting_integrity")

    async def test_required_list_and_ambiguous_selections(self):
        function = {"type": "function", "name": "fixture"}
        for mode, members, expected in [("required", [function], "accounting_integrity"),
                                        ("auto", [function], "insufficient_evidence"),
                                        ("required", [], "insufficient_evidence"),
                                        ("required", [{"type": "unknown"}], "insufficient_evidence"),
                                        ("required", [{"type": "mcp", "server_label": "fixture"}], "accounting_integrity")]:
            with self.subTest(mode=mode, members=members):
                receipt = plain()
                receipt.update(tool_choice={"type": "allowed_tools", "mode": mode, "tools": members}, usage=None)
                await self.check_receipt(receipt, expected)

    async def test_structural_rejection_precedes_other_evidence(self):
        receipt = plain()
        receipt.update(max_output_tokens=0, usage=None, tool_choice="required", model="other-model")
        await self.check_receipt(receipt, "invalid_response")

    async def test_opaque_reasoning_extensions_cannot_hide_unpriced_annotations(self):
        for annotations, expected in [([], "eligible"), ([{"type": "unknown"}], "insufficient_evidence"),
                                      (None, "insufficient_evidence")]:
            with self.subTest(annotations=annotations):
                receipt = plain()
                summary = {"type": "summary_text", "text": "Earlier summary", "annotations": annotations}
                receipt["output"].insert(0, {"type": "reasoning", "summary": [summary]})
                await self.check_receipt(receipt, expected)
