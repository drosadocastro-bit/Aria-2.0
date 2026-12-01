"""Acceptance cases for settlement of the offline text-only Responses profile."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from aria.brain.accounting import OfflineBudget, UnitRates
from aria.brain.openai import OpenAIResponses
from aria.brain.replay import ReplayExchange
from aria.brain.types import Message, ProviderError, Request
from aria.core.config import Capabilities, MemoryMode, ProviderName
from aria.core.runtime import Runtime
from aria.governance.budget import BudgetApproval, BudgetLedger, Execution
from tests.test_p1c_preflight import zero_tools

SETTINGS = Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION)
REQUEST = Request("ARIA", (Message("user", "submitted text"),))
SCHEDULES = (
    ("primary", UnitRates(3, 1, 5, 9, 4), 9_451_024, 24, 26),
    ("peer", UnitRates(2, 1, 3, 5, 6), 5_251_536, 122, 120),
)


def receipt(label, case):
    inputs, outputs, cached, short, long, reasoning = (
        (6, 2, 2, 1, 0, 1) if label == "primary" else (30, 10, 7, 3, 2, 4))
    if case in {"zero subsets", "all zero", "zero input", "zero output", "only reasoning"}:
        cached = short = long = reasoning = 0
    if case in {"all zero", "zero input"}:
        inputs = 0
    if case in {"all zero", "zero output"}:
        outputs = 0
    if case == "only reasoning":
        reasoning = outputs
    data = {
        "object": "response", "status": "completed", "model": "gpt-6-luna",
        "service_tier": "default", "tools": [], "access_programs": None,
        "tool_usage": zero_tools(),
        "output": [{"type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "answer-marker"}]}],
        "usage": {
            "input_tokens": inputs, "output_tokens": outputs,
            "total_tokens": inputs + outputs,
            "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": short + long,
                "cache_write_tokens_details": {"ttl_30m_tokens": short, "ttl_12h_tokens": long}},
            "output_tokens_details": {"reasoning_tokens": reasoning},
        },
    }
    if case in {"omit tools", "omit both"}:
        del data["tools"]
    if case in {"omit program", "omit both"}:
        del data["access_programs"]
    if case == "null tools":
        data["tools"] = None
    if case == "malformed tools":
        data["tools"] = {}
    if case == "configured tool":
        data["tools"] = [{"type": "web_search"}]
    if case == "unknown tool":
        data["tools"] = [{"type": "future_tool"}]
    if case == "program":
        data["access_programs"] = {"cyber": "standard"}
    if case == "unknown program":
        data["access_programs"] = {"future": "new"}
    if case == "malformed program":
        data["access_programs"] = []
    if case == "empty program":
        data["access_programs"] = {}
    if case == "partial aggregate":
        del data["tool_usage"]["image_gen"]
    if case == "positive tool":
        data["tool_usage"]["web_search"]["num_requests"] = 1
    if case == "invalid tool count":
        data["tool_usage"]["web_search"]["num_requests"] = False
    if case == "missing usage":
        del data["usage"]
    if case == "bad total":
        data["usage"]["total_tokens"] += 1
    return data


HELD = ("omit tools", "omit program", "omit both", "null tools", "malformed tools",
        "configured tool", "unknown tool", "program", "unknown program", "malformed program",
        "empty program", "partial aggregate", "positive tool", "missing usage")
CONTRADICTIONS = ("all zero", "zero input", "zero output", "only reasoning")


async def observe(folder, schedule, case):
    label, rates, cap, _, _ = schedule
    ledger = BudgetLedger.create_simulation(folder / "main.db", folder / "witness.db")
    authority = str(uuid4())
    ledger.approve(BudgetApproval(ledger.identity, authority, str(uuid4()), "USD",
                                  "fixture-v1", cap, int(time.time()) + 600, 1, rates))
    grant = ledger.issue(authority)
    replay = ReplayExchange(json.dumps(receipt(label, case)).encode())
    adapter = OpenAIResponses(SETTINGS, replay, replay, execution=Execution(ledger, grant))
    try:
        answer = await adapter.converse(REQUEST)
        outcome = "answer"
        disposition = getattr(answer, "accounting", None)
    except ProviderError as exc:
        outcome = exc.code.value
        disposition = None
    reopened = BudgetLedger.open(ledger.database, ledger.witness, ledger.identity)
    snapshot = reopened.inspect(authority)
    retry = OpenAIResponses(SETTINGS, replay, replay, execution=Execution(reopened, grant))
    try:
        await retry.converse(REQUEST)
        retry_result = "answer"
    except ProviderError as exc:
        retry_result = exc.code.value
    attempt = snapshot["attempts"][0]
    return {"schedule": label, "case": case, "outcome": outcome, "reply_disposition": disposition,
            "state": attempt["state"], "durable_disposition": attempt.get("accounting_disposition"),
            "held": snapshot["held_micros"], "spent": snapshot["spent_micros"],
            "available": snapshot["available_micros"], "execution_matches": attempt["execution_id"] == grant.execution_id,
            "retry": retry_result, "reads": replay.reads, "posts": replay.posts,
            "unchanged_after_retry": reopened.inspect(authority) == snapshot}


class SettlementTests(unittest.IsolatedAsyncioTestCase):
    async def check_receipts(self, cases, expected_outcome, expected_disposition):
        for schedule in SCHEDULES:
            for case in cases:
                with self.subTest(schedule=schedule[0], case=case), tempfile.TemporaryDirectory() as tmp:
                    row = await observe(Path(tmp), schedule, case)
                    cap = schedule[2]
                    charge = schedule[3] if case == "eligible" else schedule[4]
                    held = expected_disposition != "settled"
                    self.assertEqual(row["outcome"], expected_outcome)
                    self.assertEqual(row["durable_disposition"], expected_disposition)
                    self.assertEqual(row["state"], "dispatched" if held else "settled")
                    self.assertEqual((row["held"], row["spent"], row["available"]),
                                     (cap, 0, 0) if held else (0, charge, cap - charge))
                    self.assertEqual((row["retry"], row["reads"], row["posts"]), ("budget_exhausted", 1, 1))
                    self.assertTrue(row["execution_matches"] and row["unchanged_after_retry"])

    async def test_eligible_explicit_metadata_and_legitimate_zero_subsets(self):
        await self.check_receipts(("eligible", "zero subsets"), "answer", "settled")

    async def test_missing_invalid_and_unpriced_metadata_hold_after_reopen(self):
        await self.check_receipts(HELD, "answer", "insufficient_evidence")

    async def test_contradictory_exchange_rejects_and_holds_after_reopen(self):
        await self.check_receipts(CONTRADICTIONS, "accounting_integrity", "contradictory_usage")

    async def test_invalid_arithmetic_and_tool_counts_keep_the_dispatched_hold(self):
        await self.check_receipts(("bad total", "invalid tool count"), "invalid_response", "awaiting_evidence")

    async def test_volatile_budget_uses_same_release_rule(self):
        for schedule in SCHEDULES:
            label, rates, cap, cost, _ = schedule
            for case in ("eligible", *HELD, *CONTRADICTIONS):
                with self.subTest(schedule=label, case=case):
                    budget = OfflineBudget(limit_units=cap, rates=rates)
                    replay = ReplayExchange(json.dumps(receipt(label, case)).encode())
                    adapter = OpenAIResponses(SETTINGS, replay, replay, budget=budget)
                    if case in CONTRADICTIONS:
                        with self.assertRaises(ProviderError) as caught:
                            await adapter.converse(REQUEST)
                        self.assertEqual(caught.exception.code.value, "accounting_integrity")
                    else:
                        result = await adapter.converse(REQUEST)
                        self.assertEqual(result.accounting, "eligible" if case == "eligible" else "insufficient_evidence")
                    self.assertEqual((budget.held_units, budget.available_units),
                                     (0, cap - cost) if case == "eligible" else (cap, 0))

    async def test_contradictions_absent_from_next_serialized_session(self):
        for funded in (False, True):
            for case in CONTRADICTIONS:
                with self.subTest(funded=funded, case=case):
                    _, rates, cap, _, _ = SCHEDULES[0]
                    replay = ReplayExchange(json.dumps(receipt("primary", case)).encode())
                    budget = OfflineBudget(limit_units=2 * cap, rates=rates) if funded else None
                    rt = Runtime(SETTINGS, credentials=replay, transport=replay, budget=budget)
                    rt.start()
                    sent = []
                    original = ReplayExchange.post
                    async def capture(endpoint, url, **kwargs):
                        sent.append(kwargs["payload"]["input"])
                        return await original(endpoint, url, **kwargs)
                    try:
                        with patch.object(ReplayExchange, "post", capture):
                            if funded:
                                with self.assertRaises(ProviderError) as caught:
                                    await rt.converse("contradictory input")
                                self.assertEqual(caught.exception.code.value, "accounting_integrity")
                            else:
                                result = await rt.converse("contradictory input")
                                self.assertEqual(result.accounting, "contradictory_usage")
                            replay.body = json.dumps(receipt("primary", "eligible")).encode()
                            await rt.converse("subsequent turn")
                        self.assertEqual(sent[-1], [{"role": "user", "content": "subsequent turn"}])
                    finally:
                        rt.close()

    async def test_raw_counts_and_unclassified_replies_cannot_settle(self):
        from aria.brain.types import Reply, Usage
        _, rates, cap, _, _ = SCHEDULES[0]
        raw = Usage(3, 2)
        for supplied in (raw, Reply("text", raw)):
            budget = OfflineBudget(limit_units=cap, rates=rates)
            with self.assertRaises(ValueError):
                with budget.reservation() as pending:
                    pending._confirm(supplied)
            self.assertEqual((budget.held_units, budget.available_units), (cap, 0))
        budget = OfflineBudget(limit_units=cap, rates=rates)
        with self.assertRaises(AttributeError):
            with budget.reservation() as pending:
                pending.usage = raw
        self.assertEqual((budget.held_units, budget.available_units), (cap, 0))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            ledger = BudgetLedger.create_simulation(path / "main", path / "witness")
            authority = str(uuid4())
            ledger.approve(BudgetApproval(ledger.identity, authority, str(uuid4()), "USD",
                                          "test-v1", cap, int(time.time()) + 600, 1, rates))
            grant = ledger.issue(authority)
            ledger.reserve(grant)
            ledger.handoff(grant)
            for supplied in (raw, Reply("text", raw)):
                with self.assertRaises(ValueError):
                    ledger._settle(grant, supplied)
            self.assertEqual(ledger.inspect(authority)["held_micros"], cap)

    async def test_fully_cached_input_and_partial_reasoning_are_eligible(self):
        for label, rates, cap, _, _ in SCHEDULES:
            with self.subTest(schedule=label):
                data = receipt(label, "zero subsets")
                usage = data["usage"]
                usage["input_tokens_details"]["cached_tokens"] = usage["input_tokens"]
                usage["output_tokens_details"]["reasoning_tokens"] = usage["output_tokens"] - 1
                budget = OfflineBudget(limit_units=cap, rates=rates)
                replay = ReplayExchange(json.dumps(data).encode())
                result = await OpenAIResponses(SETTINGS, replay, replay, budget=budget).converse(REQUEST)
                expected = usage["input_tokens"] * rates.cached_input + usage["output_tokens"] * rates.output
                self.assertEqual((result.accounting, budget.held_units, budget.available_units),
                                 ("eligible", 0, cap - expected))
