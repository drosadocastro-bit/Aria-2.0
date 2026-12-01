import asyncio
import json
import logging
import shutil
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from aria.__main__ import terminal
from aria.brain.accounting import OfflineBudget, UnitRates
from aria.brain.openai import ENDPOINT, OpenAIResponses
from aria.brain.types import ErrorCode, Message, ProviderError, Request
from aria.core.config import Capabilities, ConfigError, ProviderName
from aria.core.runtime import Runtime
from aria.security.credentials import Service
from tests.governed_async_fixtures import ProviderClock, at_barrier, capture_diagnostics, check_diagnostics
from tests.test_p1a_integrity import counts, response

CFG = Capabilities(ProviderName.OPENAI, True)
REQ = Request("ARIA", (Message("user", "private-fixture-input"),))
RATES = UnitRates(2, 1, 3, 5, 6)
CAP = 5_251_536


def zero_tools():
    return {"image_gen":{"input_tokens":0,"input_tokens_details":{"text_tokens":0,"image_tokens":0},
                         "output_tokens":0,"output_tokens_details":{"text_tokens":0,"image_tokens":0},
                         "total_tokens":0}, "web_search":{"num_requests":0}}


def receipt(**fields):
    return response(**({"service_tier":"default","tool_usage":zero_tools()} | fields))


class CompositionTests(unittest.IsolatedAsyncioTestCase):
    async def test_raw_transport_denied_before_credential_with_or_without_fixture_units(self):
        for money in (None, OfflineBudget(limit_units=CAP,rates=RATES)):
            for factory in ("adapter", "runtime"):
                key, wire = AsyncMock(), AsyncMock()
                key.read.return_value = "private-synthetic-only"
                wire.post.return_value = receipt()
                if factory == "adapter":
                    call = OpenAIResponses(CFG,key,wire,budget=money).converse(REQ)
                else:
                    rt = Runtime(CFG,credentials=key,transport=wire,budget=money)
                    rt.start()
                    self.addCleanup(rt.close)
                    call = rt.converse("one")
                with self.assertRaises(ProviderError):
                    await call
                key.read.assert_not_called()
                wire.post.assert_not_called()

    async def test_fixed_replay_destination_and_redirects(self):
        from aria.brain.replay import ReplayExchange
        for status in (301,302,303,307,308):
            with self.subTest(status=status):
                sim = ReplayExchange(b'{"Location":"https://example.invalid/elsewhere"}',status=status)
                with self.assertRaises(ProviderError):
                    await OpenAIResponses(CFG,sim,sim).converse(REQ)
                self.assertEqual(sim.posts,1)
        sim = ReplayExchange(json.dumps(receipt()).encode())
        for url in (ENDPOINT.replace("https:","http:"), ENDPOINT+"/", ENDPOINT+"?x=1",
                    "https://example.invalid/v1/responses"):
            with self.assertRaises(ValueError):
                await sim.post(url,bearer="synthetic",payload={},timeout=1)
        self.assertEqual(sim.posts,0)
        with self.assertRaises(ValueError):
            await sim.read("joi/openai")

    async def test_fixture_pair_cannot_authorize_other_credentials_or_transport(self):
        from aria.brain.replay import ReplayExchange
        a = ReplayExchange(json.dumps(receipt()).encode())
        for key,wire in ((a,AsyncMock()),(AsyncMock(),a),(a,ReplayExchange(b"{}"))):
            with self.assertRaises(ProviderError):
                await OpenAIResponses(CFG,key,wire).converse(REQ)
        self.assertEqual((a.reads,a.posts),(0,0))
        answer=await OpenAIResponses(CFG,a,a).converse(REQ)
        self.assertEqual(answer.reported_model,"gpt-6-luna")

    async def test_governed_api_rejects_deferred_capabilities(self):
        for flag in ("persistent_memory","voice","external_actions","agent_execution"):
            with self.assertRaises(ConfigError):
                Capabilities(**{flag:True})

    async def test_terminal_diagnostic_stream_is_allowlisted(self):
        from aria.brain.replay import ReplayExchange
        body=receipt()
        sim=ReplayExchange(json.dumps(body).encode(),status=503)
        sink, diagnostics=StringIO(),StringIO()
        with self.assertNoLogs():
            await terminal(Runtime(CFG,credentials=sim,transport=sim),StringIO("private-fixture-input\n/quit\n"),sink,
                           diagnostics=diagnostics)
        self.assertEqual(json.loads(diagnostics.getvalue()),{"event":"provider_error","code":"provider_failure"})
        self.assertNotIn("private-fixture-input",sink.getvalue()+diagnostics.getvalue())
        self.assertNotIn(await sim.read(Service.OPENAI),sink.getvalue()+diagnostics.getvalue())


class GovernedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from aria.governance.budget import BudgetApproval, BudgetLedger, Execution
        from aria.brain.replay import ReplayExchange
        self.Execution=Execution
        self.Replay=ReplayExchange
        self.Ledger=BudgetLedger
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=self.root/"cost.sqlite"
        self.anchor=self.root/"witness.sqlite"
        self.ledger=BudgetLedger.create_simulation(self.db,self.anchor)
        self.approval=BudgetApproval(ledger_id=self.ledger.identity, authorization_id=str(uuid4()),
            project_id=str(uuid4()), currency="USD", pricing_version="sim-v1", limit_micros=CAP,
            expires_at=int(time.time())+3600, max_attempts=20, rates=RATES)
        self.ledger.approve(self.approval)

    def plan(self,body=None):
        sim=self.Replay(json.dumps(receipt() if body is None else body).encode())
        grant=self.ledger.issue(self.approval.authorization_id)
        return sim,grant,OpenAIResponses(CFG,sim,sim,execution=self.Execution(self.ledger,grant))

    def account(self):
        return self.ledger.inspect(self.approval.authorization_id)

    async def test_valid_zero_settles_once_and_cannot_replay(self):
        sim,_,adapter=self.plan()
        reply=await adapter.converse(REQ)
        self.assertEqual(reply.usage.total_tokens,25)
        with self.assertRaises(ProviderError):
            await adapter.converse(REQ)
        report=self.account()
        self.assertEqual((sim.reads,sim.posts,report["spent_micros"],report["held_micros"]),(1,1,70,0))
        self.assertEqual(report["available_micros"],CAP-70)
        self.assertEqual(report["attempts"][0]["state"],"settled")
        self.assertNotIn("private-fixture-input",json.dumps(report))
        self.assertNotIn(await sim.read(Service.OPENAI),json.dumps(report))

    async def test_unknown_receipts_keep_full_reserve(self):
        for label in ("positive","unknown","omitted","empty","null","tier","usage","partial","incomplete"):
            with self.subTest(label=label):
                a=replace(self.approval,authorization_id=str(uuid4()))
                self.ledger.approve(a)
                body=receipt()
                if label=="positive":body["tool_usage"]["web_search"]["num_requests"]=1
                if label=="unknown":body["tool_usage"]["future"]={"count":0}
                if label=="omitted":del body["tool_usage"]
                if label=="empty":body["tool_usage"]={}
                if label=="null":body["tool_usage"]=None
                if label=="tier":del body["service_tier"]
                if label=="usage":body["usage"]=None
                if label=="partial":del body["tool_usage"]["image_gen"]
                if label=="incomplete":body["status"]="incomplete"
                sim=self.Replay(json.dumps(body).encode())
                x=self.Execution(self.ledger,self.ledger.issue(a.authorization_id))
                op=OpenAIResponses(CFG,sim,sim,execution=x)
                if label=="incomplete":
                    with self.assertRaises(ProviderError):await op.converse(REQ)
                else:await op.converse(REQ)
                self.assertEqual(self.ledger.inspect(a.authorization_id)["held_micros"],CAP)

    async def test_malformed_known_counters_reject_and_hold(self):
        for i,(path,value) in enumerate([
            (("web_search","num_requests"),False),(("web_search","num_requests"),-1),
            (("image_gen","input_tokens"),2),(("image_gen","total_tokens"),1),
            (("image_gen","cached_tokens"),1),(("image_gen","output_tokens_details","text_tokens"),1),
            (("web_search","num_requests"),"0")]):
            with self.subTest(path=path,value=value):
                a=replace(self.approval,authorization_id=str(uuid4()));self.ledger.approve(a)
                data=receipt();node=data["tool_usage"]
                for k in path[:-1]:node=node[k]
                node[path[-1]]=value
                sim=self.Replay(json.dumps(data).encode());x=self.Execution(self.ledger,self.ledger.issue(a.authorization_id))
                with self.assertRaises(ProviderError) as caught:await OpenAIResponses(CFG,sim,sim,execution=x).converse(REQ)
                self.assertIs(caught.exception.code,ErrorCode.RESPONSE)
                self.assertEqual(self.ledger.inspect(a.authorization_id)["held_micros"],CAP)

    async def test_restart_preserves_spend_unknown_hold_and_one_shot(self):
        sim,g,op=self.plan(receipt(usage=None));await op.converse(REQ)
        fresh=self.Ledger.open(self.db,self.anchor,self.ledger.identity)
        for grant in (g,fresh.issue(self.approval.authorization_id)):
            with self.assertRaises(ProviderError):await OpenAIResponses(CFG,sim,sim,execution=self.Execution(fresh,grant)).converse(REQ)
        with self.assertRaises(ValueError):fresh.approve(self.approval)
        self.assertEqual((fresh.inspect(self.approval.authorization_id)["held_micros"],sim.posts),(CAP,1))

    async def test_reconstructed_or_stale_state_fails_closed(self):
        saved=self.root/"old.sqlite"
        shutil.copyfile(self.db,saved)
        _,_,adapter=self.plan();await adapter.converse(REQ)
        shutil.copyfile(saved,self.db)
        with self.assertRaises(ValueError):self.Ledger.open(self.db,self.anchor,self.ledger.identity)
        with self.assertRaises(ValueError):self.Ledger.open(self.root/"missing",self.anchor,self.ledger.identity)
        other=self.Ledger.create_simulation(self.root/"new",self.root/"other")
        with self.assertRaises(ValueError):other.approve(self.approval)

    async def test_revoked_expired_and_fabricated_authority_no_read(self):
        sim,g,_=self.plan()
        for grant in (replace(g,execution_id=str(uuid4())),replace(g,ledger_id=str(uuid4()))):
            with self.assertRaises(ProviderError):await OpenAIResponses(CFG,sim,sim,execution=self.Execution(self.ledger,grant)).converse(REQ)
        with patch("aria.governance.budget.time.time",return_value=self.approval.expires_at):
            with self.assertRaises(ProviderError):await OpenAIResponses(CFG,sim,sim,execution=self.Execution(self.ledger,g)).converse(REQ)
        self.ledger.revoke(self.approval.authorization_id)
        with self.assertRaises(ProviderError):await OpenAIResponses(CFG,sim,sim,execution=self.Execution(self.ledger,g)).converse(REQ)
        self.assertEqual((sim.reads,sim.posts),(0,0))

    async def test_parallel_connections_cannot_overbook_or_reuse(self):
        from threading import Barrier
        for same in (False, True):
            a=replace(self.approval,authorization_id=str(uuid4()));self.ledger.approve(a)
            g=self.ledger.issue(a.authorization_id);h=g if same else self.ledger.issue(a.authorization_id)
            gate=Barrier(2)
            def admit(grant):
                other=self.Ledger.open(self.db,self.anchor,self.ledger.identity)
                gate.wait(5)
                try:other.reserve(grant)
                except ValueError:return False
                return True
            with ThreadPoolExecutor(2) as pool:results=list(pool.map(admit,(g,h)))
            self.assertEqual(sorted(results),[False,True])
            self.assertEqual(self.ledger.inspect(a.authorization_id)["held_micros"],CAP)

    async def test_bad_approval_and_request_limit(self):
        for change in (dict(limit_micros=True),dict(currency="usd"),dict(pricing_version=""),dict(expires_at=1),
                       dict(rates=UnitRates(0,0,0,0,0)),dict(max_attempts=0)):
            with self.assertRaises(ValueError):self.ledger.approve(replace(self.approval,authorization_id=str(uuid4()),**change))
        a=replace(self.approval,authorization_id=str(uuid4()),max_attempts=1);self.ledger.approve(a)
        self.ledger.issue(a.authorization_id)
        with self.assertRaises(ValueError):self.ledger.issue(a.authorization_id)

    async def test_governed_cancel_timeout_and_close_on_both_sides(self):
        for kind in ("cancel", "timeout", "close", "revoke"):
            for stage in ("read", "post"):
                with self.subTest(kind=kind, stage=stage):
                    approval = replace(self.approval, authorization_id=str(uuid4()))
                    self.ledger.approve(approval)
                    sim = self.Replay(json.dumps(receipt()).encode())
                    entered = asyncio.get_running_loop().create_future()
                    release = asyncio.Event()
                    original = getattr(self.Replay, stage)

                    async def paused(instance, *args, **kwargs):
                        entered.set_result(None)
                        await release.wait()
                        return await original(instance, *args, **kwargs)

                    execution = self.Execution(self.ledger, self.ledger.issue(approval.authorization_id))
                    rt = Runtime(CFG, credentials=sim, transport=sim, execution=execution)
                    rt.start()
                    clock = ProviderClock()
                    try:
                        with patch.object(self.Replay, stage, paused), clock.install():
                            if kind == "timeout":
                                adapter = OpenAIResponses(CFG, sim, sim, execution=execution, timeout=.1)
                                operation = adapter.converse(REQ)
                            else:
                                operation = rt.converse("private-fixture-input")

                            async with at_barrier(operation, entered) as task:
                                before = self.ledger.inspect(approval.authorization_id)
                                self.assertEqual(before["held_micros"], CAP)
                                self.assertEqual(before["attempts"][0]["state"],
                                                 "reserved" if stage == "read" else "dispatched")
                                if kind == "timeout":
                                    self.assertEqual(clock.deadline, .1)
                                    clock.expire()
                                    with self.assertRaises(ProviderError) as caught:
                                        await task
                                    self.assertIs(caught.exception.code, ErrorCode.TIMEOUT)
                                    self.assertTrue(clock.timer.expired())
                                elif kind == "cancel":
                                    task.cancel()
                                    with self.assertRaises(asyncio.CancelledError):
                                        await task
                                elif kind == "close":
                                    rt.close()
                                    release.set()
                                    with self.assertRaises(RuntimeError):
                                        await task
                                else:
                                    self.ledger.revoke(approval.authorization_id)
                                    release.set()
                                    if stage == "post":
                                        await task
                                    else:
                                        with self.assertRaises(ProviderError) as caught:
                                            await task
                                        self.assertIs(caught.exception.code, ErrorCode.BUDGET)
                    finally:
                        rt.close()

                    report = self.ledger.inspect(approval.authorization_id)
                    self.assertEqual(report["held_micros"], CAP if stage == "post" and kind in ("timeout", "cancel") else 0)
                    self.assertEqual(report["spent_micros"], 70 if stage == "post" and kind in ("revoke", "close") else 0)
                    self.assertEqual(sim.posts, int(stage == "post" and kind in ("revoke", "close")))

    async def test_copy_of_both_stores_cannot_fork_authority(self):
        _, g, _ = self.plan()
        clone = self.root/"clone"
        anchor = self.root/"clone-witness"
        shutil.copyfile(self.db,clone)
        shutil.copyfile(self.anchor,anchor)
        with self.assertRaises(ValueError):
            self.Ledger.open(clone,anchor,g.ledger_id)

    async def test_governed_mock_never_promotes_external_io(self):
        _,g,_=self.plan()
        key,wire=AsyncMock(),AsyncMock()
        with self.assertRaises(ProviderError) as err:
            await OpenAIResponses(CFG,key,wire,execution=self.Execution(self.ledger,g)).converse(REQ)
        self.assertIs(err.exception.code,ErrorCode.UNAVAILABLE)
        key.read.assert_not_called()
        wire.post.assert_not_called()
        self.assertEqual(self.account()["attempts"][0]["state"],"issued")

    async def test_false_echoed_tool_list_must_not_release(self):
        _,_,op=self.plan(receipt(tools=False))
        await op.converse(REQ)
        self.assertEqual(self.account()["held_micros"],CAP)

    async def test_safe_cancel_diagnostic_and_ledger(self):
        sim, grant, _ = self.plan()
        entered = asyncio.get_running_loop().create_future()

        async def interrupt(instance, *args, **kwargs):
            entered.set_result(None)
            await asyncio.Event().wait()

        diagnostics, sink = StringIO(), StringIO()
        private_input, cancel_detail = "private-fixture-input", "private-cancel-detail"
        rt = Runtime(CFG, credentials=sim, transport=sim, execution=self.Execution(self.ledger, grant))
        with capture_diagnostics() as records, patch.object(self.Replay, "post", interrupt), ProviderClock().install():
            operation = terminal(rt, StringIO(private_input + "\n"), sink, diagnostics=diagnostics)
            async with at_barrier(operation, entered) as task:
                task.cancel(cancel_detail)
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertTrue(task.cancelled())

        self.assertEqual(json.loads(diagnostics.getvalue()), {"event": "provider_cancelled"})
        report = self.account()
        self.assertEqual(report["held_micros"], CAP)
        self.assertEqual(report["spent_micros"], 0)
        credential = await sim.read(Service.OPENAI)
        private = (cancel_detail, private_input, credential)
        collected = diagnostics.getvalue() + sink.getvalue() + json.dumps(report)
        for value in private:
            self.assertNotIn(value, collected)
        check_diagnostics(records, private)

        # The format hides the credential from the message. It still exists in LogRecord.args.
        with capture_diagnostics() as control:
            logging.getLogger("aria.test").warning("fixture %.0s", credential)
        self.assertNotIn(credential, control[0].getMessage())
        with self.assertRaisesRegex(AssertionError, "Private fixture value"):
            check_diagnostics(control, private)

    async def test_counter_details_and_limits_at_replay_boundary(self):
        body=receipt()
        image=body["tool_usage"]["image_gen"]
        image.update(cached_tokens=0,cached_tokens_details={"cached_text_tokens":0,"cached_image_tokens":0})
        _,_,op=self.plan(body)
        await op.converse(REQ)
        self.assertEqual(self.account()["spent_micros"],70)
        for raw in (b" " * 65_537, b'{"model":"one","model":"two"}', b"\xff", b'{"invalid":NaN}'):
            sim=self.Replay(raw)
            with self.assertRaises(ValueError):
                await sim.post(ENDPOINT,bearer="synthetic",payload={},timeout=1)
        sim=self.Replay(b"{}")
        with self.assertRaises(ValueError):
            await sim.post(ENDPOINT,bearer="synthetic",payload={"x":"x"*33000},timeout=1)
        self.assertEqual(sim.posts,0)

    async def test_no_dispatch_after_synchronous_admission_exhausts_deadline(self):
        sim,g,_=self.plan()
        adapted=OpenAIResponses(CFG,sim,sim,timeout=.01,execution=self.Execution(self.ledger,g))
        reserve=self.Ledger.reserve
        def slow(ledger,grant):
            reserve(ledger,grant)
            time.sleep(.03)
        with patch.object(self.Ledger,"reserve",slow):
            with self.assertRaises(ProviderError) as caught:
                await adapted.converse(REQ)
        self.assertIs(caught.exception.code,ErrorCode.TIMEOUT)
        self.assertEqual((sim.reads,sim.posts,self.account()["held_micros"]),(0,0,0))


    async def test_two_governed_runtimes_only_one_lookup_and_post(self):
        sims = [self.Replay(json.dumps(receipt()).encode()) for _ in range(2)]
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.Replay.post
        async def delayed(instance, *args, **kwargs):
            if instance is sims[0]:
                entered.set()
                await release.wait()
            return await original(instance, *args, **kwargs)
        runtimes = []
        for sim in sims:
            ledger = self.Ledger.open(self.db,self.anchor,self.ledger.identity)
            x = self.Execution(ledger,ledger.issue(self.approval.authorization_id))
            rt = Runtime(CFG,credentials=sim,transport=sim,execution=x)
            rt.start()
            self.addCleanup(rt.close)
            runtimes.append(rt)
        with patch.object(self.Replay,"post",delayed):
            first = asyncio.create_task(runtimes[0].converse("first fixture"))
            try:
                await asyncio.wait_for(entered.wait(),2)
                self.assertEqual(self.account()["held_micros"],CAP)
                with self.assertRaises(ProviderError) as err:
                    await runtimes[1].converse("competing fixture")
                self.assertIs(err.exception.code,ErrorCode.BUDGET)
            finally:
                release.set()
                await first
        self.assertEqual([(sim.reads,sim.posts) for sim in sims],[(1,1),(0,0)])
        self.assertEqual(self.account()["spent_micros"],70)

    async def test_failed_handoff_and_invalid_total_retain_full_exposure(self):
        for status, data in ((503,receipt()), (200,receipt(usage=counts() | {"total_tokens":0}))):
            a = replace(self.approval,authorization_id=str(uuid4()))
            self.ledger.approve(a)
            sim = self.Replay(json.dumps(data).encode(),status=status)
            op = OpenAIResponses(CFG,sim,sim,execution=self.Execution(self.ledger,self.ledger.issue(a.authorization_id)))
            with self.assertRaises(ProviderError):
                await op.converse(REQ)
            report=self.ledger.inspect(a.authorization_id)
            self.assertEqual((report["available_micros"],report["held_micros"],sim.posts),(0,CAP,1))

