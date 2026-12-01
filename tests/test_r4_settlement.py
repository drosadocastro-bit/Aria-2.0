"""Cross-field settlement rules for a completed, tool-free offline exchange."""
import asyncio
from collections import Counter
from itertools import product
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from aria.brain import openai
from aria.brain.accounting import OfflineBudget, UnitRates
from aria.brain.openai import OpenAIResponses
from aria.brain.replay import ReplayExchange
from aria.brain.types import Message, ProviderError, Request
from aria.core.config import Capabilities, MemoryMode, ProviderName
from aria.core.runtime import Runtime
from aria.governance.budget import BudgetApproval, BudgetLedger, Execution
from tests.test_p1c_preflight import zero_tools

CONFIG = Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION)
REQUEST = Request("Offline review", (Message("user", "a question"),))
ABSENT = object()
# Rates, ordinary/cache/short-write/long-write/output/reasoning counts, reserve, charge.
SCHEDULES = {
    "primary": ((3, 1, 5, 9, 4), (3, 2, 1, 0, 2, 1), 9_451_024, 24),
    "peer": ((2, 1, 3, 5, 6), (18, 7, 3, 2, 10, 4), 5_251_536, 122),
    "third": ((13, 2, 11, 7, 17), (5, 5, 4, 3, 7, 6), 13_654_352, 259),
    "fresh": ((11, 2, 7, 13, 17), (7, 3, 2, 1, 4, 1), 13_654_352, 178),
}
CHOICES = {
    "absent": ABSENT, "none": "none", "auto": "auto", "required": "required",
    "image": {"type": "image_generation"}, "function": {"type": "function", "name": "fixture"},
    "bool": False, "null": None, "unknown": {"type": "future"}, "bad function": {"type": "function"},
}
BOUNDS = {
    "absent": ABSENT, "null": None, "below": 16, "equal": 32, "higher": 64,
    "above requested": 512, "string": "32", "bool": True, "negative": -1, "zero": 0,
    "float": 32.0, "mapping": {},
}
TOOLS = ("empty", "nonempty", "missing")
HOSTED = ("zero", "positive", "partial", "invalid")
COMPLETION = ("completed", "incomplete")
USAGE = ("ordinary", "all reasoning", "missing", "bad total")


def base_receipt(counts):
    ordinary, cached, short, long, output, reasoning = counts
    inputs = ordinary + cached + short + long
    return {"object": "response", "status": "completed", "model": "gpt-6-luna",
            "service_tier": "default", "tools": [], "access_programs": None, "tool_usage": zero_tools(),
            "output": [{"type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "visible"}]}],
            "usage": {"input_tokens": inputs, "output_tokens": output, "total_tokens": inputs + output,
                      "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": short + long,
                          "cache_write_tokens_details": {"ttl_30m_tokens": short, "ttl_12h_tokens": long}},
                      "output_tokens_details": {"reasoning_tokens": reasoning}}}


def receipt_for(choice, tools, activity, bound, completion, counters):
    body = base_receipt((3, 2, 1, 0, 32, 4))
    body["status"] = completion
    if CHOICES[choice] is not ABSENT:
        body["tool_choice"] = CHOICES[choice]
    if BOUNDS[bound] is not ABSENT:
        body["max_output_tokens"] = BOUNDS[bound]
    if tools == "nonempty":
        body["tools"] = [{"type": "function", "name": "fixture"}]
    elif tools == "missing":
        del body["tools"]
    if activity == "positive":
        body["tool_usage"]["web_search"]["num_requests"] = 1
    elif activity == "partial":
        del body["tool_usage"]["image_gen"]
    elif activity == "invalid":
        body["tool_usage"]["web_search"]["num_requests"] = False
    if counters == "all reasoning":
        body["usage"]["output_tokens_details"]["reasoning_tokens"] = 32
    elif counters == "missing":
        del body["usage"]
    elif counters == "bad total":
        body["usage"]["total_tokens"] -= 1
    return body


def expected_case(choice, tools, activity, bound, completion, counters):
    """Case labels encode predeclared expectations independently of candidate helper calls."""
    if completion == "incomplete" or counters == "bad total" or activity == "invalid":
        return "invalid_response"
    if choice in {"required", "image", "function"} or counters == "all reasoning":
        return "accounting_integrity"
    if counters == "ordinary" and bound in {"below", "zero"}:
        return "accounting_integrity"
    if (choice in {"absent", "none", "auto"} and tools == "empty" and activity == "zero"
            and counters == "ordinary" and bound in {"absent", "null", "equal", "higher", "above requested"}):
        return "eligible"
    return "insufficient_evidence"


def expected_case_r6(choice, tools, activity, bound, completion, counters):
    """A visible answer cannot fit a zero ceiling, even if base usage is absent."""
    prior = expected_case(choice, tools, activity, bound, completion, counters)
    if prior == "insufficient_evidence" and bound == "zero":
        return "accounting_integrity"
    return prior


async def outcome(port, request):
    try:
        reply = await port.converse(request)
    except ProviderError as err:
        return err.code.value
    return reply.accounting.value


async def cartesian_results():
    totals = Counter()
    rates, _, cap, _ = SCHEDULES["primary"]
    for case in product(CHOICES, TOOLS, HOSTED, BOUNDS, COMPLETION, USAGE):
        expected = expected_case_r6(*case)
        replay = ReplayExchange(json.dumps(receipt_for(*case)).encode())
        budget = OfflineBudget(limit_units=2 * cap, rates=UnitRates(*rates))
        adapter = OpenAIResponses(CONFIG, replay, replay, budget=budget)
        observed = await outcome(adapter, REQUEST)
        balances = (budget.held_units, budget.available_units)
        required = (0, 2 * cap - 144) if expected == "eligible" else (cap, cap)
        if (observed, balances, replay.reads, replay.posts) != (expected, required, 1, 1):
            raise AssertionError((case, expected, required, observed, balances, replay.reads, replay.posts))
        totals[observed] += 1
    return dict(totals)


async def durable_row(folder, schedule, label, choice, bound, output32=False):
    rates, counts, cap, cost = SCHEDULES[schedule]
    body = base_receipt(counts)
    if output32:
        usage = body["usage"]
        usage.update(output_tokens=32, total_tokens=usage["input_tokens"] + 32)
        usage["output_tokens_details"]["reasoning_tokens"] = 4
        cost += (32 - counts[4]) * rates[4]
    if choice is not ABSENT:
        body["tool_choice"] = choice
    if bound is not ABSENT:
        body["max_output_tokens"] = bound
    main, witness = folder / "main", folder / "witness"
    ledger = BudgetLedger.create_simulation(main, witness)
    authority = str(uuid4())
    ledger.approve(BudgetApproval(ledger.identity, authority, str(uuid4()), "USD", "r4-fixture",
                                  2 * cap, int(time.time()) + 600, 1, UnitRates(*rates)))
    grant = ledger.issue(authority)
    replay = ReplayExchange(json.dumps(body).encode())
    result = await outcome(OpenAIResponses(CONFIG, replay, replay, execution=Execution(ledger, grant)), REQUEST)
    reopened = BudgetLedger.open(main, witness, ledger.identity)
    first = reopened.inspect(authority)
    retry = await outcome(OpenAIResponses(CONFIG, replay, replay, execution=Execution(reopened, grant)), REQUEST)
    after = BudgetLedger.open(main, witness, ledger.identity).inspect(authority)
    return {"case": label, "schedule": schedule, "synthetic_rates": rates, "cap": cap,
            "eligible_cost": cost, "first_outcome": result, "retry_outcome": retry, "reads": replay.reads,
            "posts": replay.posts, "grant_matches": after["attempts"][0]["execution_id"] == grant.execution_id,
            "unchanged_on_retry": first == after, "after_reopen": after}


DURABLE_CASES = (
    ("historical eligible", ABSENT, ABSENT, False, "eligible"),
    ("explicit none", "none", None, False, "eligible"),
    ("equal", "auto", 32, True, "eligible"),
    ("larger", "auto", 256, True, "eligible"),
    ("required", "required", ABSENT, False, "accounting_integrity"),
    ("forced image", {"type": "image_generation"}, None, False, "accounting_integrity"),
    ("forced function", {"type": "function", "name": "fixture"}, 64, True, "accounting_integrity"),
    ("invalid selection", False, 64, True, "insufficient_evidence"),
    ("32 against 16", "none", 16, True, "accounting_integrity"),
    ("invalid bound", "none", "32", True, "insufficient_evidence"),
)


class UnifiedSettlementTests(unittest.IsolatedAsyncioTestCase):
    async def test_cross_field_product_through_funded_adapter(self):
        totals = await cartesian_results()
        self.assertEqual(sum(totals.values()), 11520)
        self.assertEqual(totals["eligible"], 15)
        self.assertEqual(set(totals), {"eligible", "invalid_response", "accounting_integrity", "insufficient_evidence"})

    async def test_four_schedules_persist_exact_balances_and_consume_grant(self):
        for schedule in SCHEDULES:
            for label, choice, bound, output32, expected in DURABLE_CASES:
                with self.subTest(schedule=schedule, case=label), tempfile.TemporaryDirectory() as folder:
                    row = await durable_row(Path(folder), schedule, label, choice, bound, output32)
                    snap = row["after_reopen"]
                    self.assertEqual(row["first_outcome"], expected)
                    self.assertEqual((row["retry_outcome"], row["reads"], row["posts"]), ("budget_exhausted", 1, 1))
                    self.assertTrue(row["grant_matches"] and row["unchanged_on_retry"])
                    cap, charge = row["cap"], row["eligible_cost"]
                    expected_money = (0, charge, 2 * cap - charge) if expected == "eligible" else (cap, 0, cap)
                    self.assertEqual((snap["held_micros"], snap["spent_micros"], snap["available_micros"]), expected_money)
                    state, reason = {"eligible": ("settled", "settled"),
                                     "accounting_integrity": ("dispatched", "contradictory_usage"),
                                     "insufficient_evidence": ("dispatched", "insufficient_evidence")}[expected]
                    self.assertEqual((snap["attempts"][0]["state"], snap["attempts"][0]["accounting_disposition"]),
                                     (state, reason))

    async def test_limit_is_the_value_in_the_submitted_request(self):
        # Instrument one fixture request with a stricter limit than the global 256-token maximum.
        original = openai._payload
        def constrained(request):
            return original(request) | {"max_output_tokens": 16}
        for received in (ABSENT, None, 32, 256):
            with self.subTest(received=received):
                body = receipt_for("none", "empty", "zero", "absent", "completed", "ordinary")
                if received is not ABSENT:
                    body["max_output_tokens"] = received
                replay = ReplayExchange(json.dumps(body).encode())
                rates, _, cap, _ = SCHEDULES["primary"]
                budget = OfflineBudget(limit_units=cap, rates=UnitRates(*rates))
                with patch.object(openai, "_payload", constrained):
                    status = await outcome(OpenAIResponses(CONFIG, replay, replay, budget=budget), REQUEST)
                self.assertEqual((status, budget.held_units, budget.available_units), ("accounting_integrity", cap, 0))

    async def test_funded_and_diagnostic_history_follow_the_disposition(self):
        for funded in (True, False):
            for choice, bound, expected, retain in (("required", "equal", "contradictory_usage", False),
                                                    ("auto", "below", "contradictory_usage", False),
                                                    ("bool", "equal", "insufficient_evidence", True),
                                                    ("auto", "equal", "eligible", True)):
                with self.subTest(funded=funded, choice=choice, bound=bound):
                    rates, _, cap, _ = SCHEDULES["primary"]
                    budget = OfflineBudget(limit_units=2 * cap, rates=UnitRates(*rates)) if funded else None
                    first = receipt_for(choice, "empty", "zero", bound, "completed", "ordinary")
                    replay = ReplayExchange(json.dumps(first).encode())
                    rt = Runtime(CONFIG, credentials=replay, transport=replay, budget=budget)
                    rt.start()
                    inputs = []
                    post = ReplayExchange.post
                    async def capture(exchange, url, **kwargs):
                        inputs.append([m["content"] for m in kwargs["payload"]["input"]])
                        return await post(exchange, url, **kwargs)
                    try:
                        with patch.object(ReplayExchange, "post", capture):
                            status = await outcome(rt, "first")
                            replay.body = json.dumps(base_receipt(SCHEDULES["primary"][1])).encode()
                            self.assertEqual(await outcome(rt, "next"), "eligible")
                    finally:
                        rt.close()
                    self.assertEqual(status, "accounting_integrity" if funded and not retain else expected)
                    self.assertEqual(inputs[-1], ["first", "visible", "next"] if retain else ["next"])
