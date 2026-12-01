"""Synthetic integer rate units. No account, currency conversion or live account budget."""
import asyncio
import unittest
from tests.fixture_binding import WiredFixtureCase

from aria.brain.types import ProviderError
from aria.core.runtime import Runtime
from tests.test_p1a_integrity import Backend, SETTINGS, counts, response


class AccountingBudgetTests(WiredFixtureCase):
    def setUp(self):
        try:
            from aria.brain.accounting import OfflineBudget, UnitRates
        except ImportError:
            self.fail("offline reservation boundary is absent")
        self.make = lambda limit: OfflineBudget(limit_units=limit, rates=UnitRates(
            ordinary_input=2,cached_input=1,write_30m=3,write_12h=5,output=6))
        self.bound = 1_050_000 * 5 + 256 * 6

    def runtime(self, budget, io):
        rt = self.fixture_runtime(SETTINGS, credentials=io, transport=io, budget=budget)
        rt.start()
        self.addCleanup(rt.close)
        return rt

    async def test_declines_before_post_and_settles_disjoint_categories(self):
        low, io = self.make(self.bound-1), Backend()
        with self.assertRaises(ProviderError) as caught:
            await self.runtime(low, io).converse("blocked")
        self.assertEqual(caught.exception.code.value,"budget_exhausted")
        self.assertEqual(len(io.sent),0)
        budget = self.make(self.bound)
        rt = self.runtime(budget,io)
        reply = await rt.converse("first")
        self.assertEqual(reply.usage.total_tokens,25)
        self.assertEqual(budget.available_units,self.bound-(10*2+6+3*3+5+5*6))
        self.assertEqual(budget.held_units,0)
        with self.assertRaises(ProviderError):
            await rt.converse("another")
        self.assertEqual(len(io.sent),1)

    async def test_unknown_write_lifetime_uses_upper_rate(self):
        budget, io = self.make(self.bound), Backend()
        u=counts()
        del u["input_tokens_details"]["cache_write_tokens_details"]
        io.body=response(usage=u)
        await self.runtime(budget,io).converse("fixture")
        self.assertEqual(budget.available_units,self.bound-(10*2+6+4*5+5*6))

    async def test_unsettled_handoffs_never_release_capacity(self):
        for mode in ("missing","wrong-total","mismatch","transport","cancel"):
            with self.subTest(mode=mode):
                b,io=self.make(self.bound),Backend()
                rt=self.runtime(b,io)
                if mode=="missing":
                    io.body=response(usage=None)
                    self.assertIsNone((await rt.converse("trial")).usage)
                elif mode=="cancel":
                    io.pause="post"
                    task=asyncio.create_task(rt.converse("trial"))
                    await asyncio.wait_for(io.entered.wait(),1)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                else:
                    if mode=="transport": io.fail="post"
                    elif mode=="mismatch": io.body=response(model="other")
                    else: io.body=response(usage=counts()|{"total_tokens":0})
                    with self.assertRaises(ProviderError):
                        await rt.converse("trial")
                io.pause=io.fail=None
                io.body=response()
                self.assertEqual((b.held_units,b.available_units),(self.bound,0))
                with self.assertRaises(ProviderError) as blocked:
                    await rt.converse("followup")
                self.assertEqual(blocked.exception.code.value,"budget_exhausted")
                self.assertEqual(len(io.sent),1)

    async def test_shared_budget_reserves_before_yield_to_transport(self):
        b,io1,io2=self.make(self.bound),Backend(),Backend()
        first,second=self.runtime(b,io1),self.runtime(b,io2)
        io1.pause="post"
        job=asyncio.create_task(first.converse("inflight"))
        try:
            await asyncio.wait_for(io1.entered.wait(),1)
            self.assertEqual(b.held_units,self.bound)
            with self.assertRaises(ProviderError) as blocked:
                await second.converse("competing")
            self.assertEqual(blocked.exception.code.value,"budget_exhausted")
            self.assertEqual(io2.sent,[])
        finally:
            io1.release.set()
            await job
        self.assertEqual(b.held_units,0)

    async def test_uncosted_tier_or_tool_usage_and_timeout_keep_full_reservation(self):
        from aria.brain.openai import OpenAIResponses
        from aria.brain.types import Message, Request
        for fields in ({"service_tier":"priority"}, {"tool_usage":{"web_search":{"num_requests":1}}},
                       {"tool_usage":False}):
            b, io = self.make(self.bound), Backend()
            io.body = response(**fields)
            await self.runtime(b,io).converse("unpriced")
            self.assertEqual((b.held_units,b.available_units),(self.bound,0))
        for where in ("read","post"):
            io, b = Backend(), self.make(self.bound)
            io.pause = where
            adapter = self.fixture_adapter(SETTINGS,io,io,timeout=0.05,budget=b)
            with self.assertRaises(ProviderError) as caught:
                await adapter.converse(Request("ARIA",(Message("user","timeout"),)))
            self.assertEqual(caught.exception.code.value,"timeout")
            self.assertEqual(b.held_units, self.bound if where=="post" else 0)

    async def test_invalid_budget_inputs(self):
        from aria.brain.accounting import UnitRates
        for invalid in (-1,True,4.5):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.make(invalid)
                with self.assertRaises(ValueError):
                    UnitRates(1,1,invalid,1,1)
