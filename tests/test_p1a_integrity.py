"""Offline receipt, cancellation and accounting controls. All credentials are generated fixtures."""
import asyncio
import traceback
import unittest
from tests.fixture_binding import WiredFixtureCase
from copy import deepcopy
from unittest.mock import patch

from aria.brain import openai
from aria.brain.types import ErrorCode, ProviderError
from aria.core.config import Capabilities, MemoryMode, ProviderName
from aria.core.runtime import Runtime

FIXTURE = "-".join(("disposable", "test", "canary"))
SETTINGS = Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION)


def counts():
    return {"input_tokens": 20, "output_tokens": 5, "total_tokens": 25,
            "input_tokens_details": {"cached_tokens": 6, "cache_write_tokens": 4,
                "cache_write_tokens_details": {"ttl_30m_tokens": 3, "ttl_12h_tokens": 1}},
            "output_tokens_details": {"reasoning_tokens": 2}}


def response(**changes):
    return {"model": "gpt-6-luna", "status": "completed", "usage": counts(), "service_tier":"default",
            "tools": [], "access_programs": None,
            "tool_usage":{"web_search":{"num_requests":0},"image_gen":{"input_tokens":0,
                "input_tokens_details":{"text_tokens":0,"image_tokens":0},"output_tokens":0,"total_tokens":0}}, "output": [
        {"type": "message", "status": "completed", "phase": "final_answer", "role": "assistant",
         "content": [{"type": "output_text", "text": "accepted"}]}]} | changes


class Backend:
    def __init__(self):
        self.body = response()
        self.reads = 0
        self.sent = []
        self.pause = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.fail = None

    async def wait(self, where):
        if self.pause == where:
            self.entered.set()
            await self.release.wait()
        if self.fail == where:
            raise ConnectionError(FIXTURE)
        if self.fail == "cancel-" + where:
            raise asyncio.CancelledError(FIXTURE)

    async def read(self, service):
        self.reads += 1
        await self.wait("read")
        return FIXTURE

    async def post(self, url, *, bearer, payload, timeout):
        self.sent.append(deepcopy(payload))
        await self.wait("post")
        return self.body


class IntegrityTests(WiredFixtureCase):
    def setUp(self):
        self.io = Backend()
        self.rt = self.fixture_runtime(SETTINGS, credentials=self.io, transport=self.io)
        self.rt.start()
        self.addCleanup(self.rt.close)

    async def check_rejected(self, body):
        self.io.body = response()
        self.rt.set_memory(MemoryMode.OFF)
        self.rt.set_memory(MemoryMode.SESSION)
        await self.rt.converse("prior")
        self.io.body = body
        try:
            await self.rt.converse("trial")
        except ProviderError as exc:
            outcome = exc.code.value
        else:
            outcome = "returned answer"
        self.io.body = response()
        await self.rt.converse("next")
        sent = [m["content"] for m in self.io.sent[-1]["input"]]
        self.assertEqual((outcome, sent), ("invalid_response", ["prior", "accepted", "next"]))

    async def test_R104_other_family(self):
        await self.check_rejected(response(model="gpt-6.2-sol"))

    async def test_R104_missing_malformed_or_unlisted(self):
        missing = response()
        del missing["model"]
        for body in [missing] + [response(model=value) for value in
                (None, False, 12, [], {}, "", " gpt-6-luna", "GPT-6-LUNA", "gpt-6-luna-2099-01-01")]:
            with self.subTest(model=body.get("model")):
                await self.check_rejected(body)

    async def test_R104_matching_receipt_retains_provenance(self):
        reply = await self.rt.converse("question")
        self.assertEqual(self.io.sent[0]["model"], "gpt-6-luna")
        self.assertEqual((getattr(reply, "requested_model", None), getattr(reply, "reported_model", None)),
                         ("gpt-6-luna", "gpt-6-luna"))
        self.assertEqual(len(self.io.sent), 1)

    async def test_R104_exact_additional_id_requires_explicit_policy(self):
        alternate = "synthetic-approved-snapshot"
        self.io.body = response(model=alternate)
        with patch.object(openai, "PERMITTED_RESPONSE_MODELS", frozenset({"gpt-6-luna", alternate}), create=True):
            reply = await self.rt.converse("question")
            self.assertEqual((getattr(reply, "requested_model", None), getattr(reply, "reported_model", None)),
                             ("gpt-6-luna", alternate))
        await self.check_rejected(response(model=alternate))

    async def test_R106_original_wrong_total(self):
        u = counts()
        u.update(input_tokens=2, output_tokens=3, total_tokens=1)
        u["input_tokens_details"] = {"cached_tokens": 0, "cache_write_tokens": 0}
        u["output_tokens_details"] = {"reasoning_tokens": 0}
        await self.check_rejected(response(usage=u))

    async def test_R106_required_counts_and_objects(self):
        for path in (("input_tokens",), ("output_tokens",), ("total_tokens",), ("input_tokens_details",),
                     ("output_tokens_details",), ("input_tokens_details","cached_tokens"),
                     ("input_tokens_details","cache_write_tokens"), ("output_tokens_details","reasoning_tokens"),
                     ("input_tokens_details","cache_write_tokens_details","ttl_12h_tokens"),
                     ("input_tokens_details","cache_write_tokens_details","ttl_30m_tokens")):
            with self.subTest(path=path):
                u = counts()
                target = u
                for key in path[:-1]:
                    target = target[key]
                del target[path[-1]]
                await self.check_rejected(response(usage=u))

    async def test_R106_reject_malformed_numeric_details_and_impossible_subsets(self):
        for path, value in [(("total_tokens",), True), (("total_tokens",),25.0), (("input_tokens",),-1),
                (("output_tokens",),"5"), (("input_tokens_details",),False), (("output_tokens_details",),[]),
                (("output_tokens_details","reasoning_tokens"),6), (("input_tokens_details","cached_tokens"),17),
                (("input_tokens_details","cache_write_tokens"),-1), (("input_tokens_details","cached_tokens"),1.5),
                (("input_tokens_details","cache_write_tokens_details"),None),
                (("input_tokens_details","cache_write_tokens_details","ttl_12h_tokens"),True),
                (("input_tokens_details","cache_write_tokens_details","ttl_30m_tokens"),4)]:
            with self.subTest(path=path,value=value):
                u = counts()
                target = u
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                await self.check_rejected(response(usage=u))

    async def test_R106_valid_subsets_and_optional_ttl(self):
        for split in (True, False):
            u = counts()
            if not split:
                del u["input_tokens_details"]["cache_write_tokens_details"]
            self.io.body = response(usage=u)
            actual = (await self.rt.converse("valid")).usage
            self.assertEqual([getattr(actual,k,None) for k in
                ("total_tokens","ordinary_input_tokens","cached_tokens","cache_write_tokens","reasoning_tokens")],
                [25,10,6,4,2])
            self.assertEqual(getattr(actual,"ttl_12h_tokens",None), 1 if split else None)
            self.assertEqual(getattr(actual,"ttl_30m_tokens",None), 3 if split else None)

    async def test_R106_usage_absent_or_null_is_unknown(self):
        for omitted in (False, True):
            self.io.body = response(usage=None)
            if omitted:
                del self.io.body["usage"]
            result = await self.rt.converse("no receipt")
            self.assertIsNone(result.usage)
            self.assertEqual(result.text,"accepted")

    async def test_R106_zero_boundaries_and_unrecognized_dimensions(self):
        zero = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                "output_tokens_details": {"reasoning_tokens": 0}}
        self.io.body = response(usage=zero)
        self.assertEqual((await self.rt.converse("zero")).usage.total_tokens, 0)
        at_limit = zero | {"input_tokens": 1_049_744, "output_tokens": 256, "total_tokens": 1_050_000}
        self.io.body = response(usage=at_limit)
        self.assertEqual((await self.rt.converse("limit")).usage.output_tokens, 256)
        for bad in (at_limit | {"input_tokens": 1_049_745, "total_tokens": 1_050_001},
                    zero | {"new_billable_category": 7},
                    zero | {"total_tokens": False}, zero | {"input_tokens": float("inf")},
                    zero | {"output_tokens_details": {"reasoning_tokens": float("nan")}}):
            with self.subTest(bad=bad):
                await self.check_rejected(response(usage=bad))

    async def test_R107_success_and_revocation_read_per_call(self):
        with self.assertNoLogs():
            reply = await self.rt.converse("normal")
            self.assertFalse(FIXTURE in repr(reply))
            self.io.fail = "read"
            with self.assertRaises(ProviderError) as caught:
                await self.rt.converse("revoked")
        self.assertIs(caught.exception.code, ErrorCode.CREDENTIAL)
        self.assertEqual((self.io.reads, len(self.io.sent)), (2, 1))

    def check_cancellation(self, exc):
        # Only serialize provider-side frames from this controlled fixture. Never emit their contents.
        tb = exc.__traceback__
        while tb and tb.tb_frame.f_globals.get("__name__") != openai.__name__:
            tb = tb.tb_next
        self.assertIsNotNone(tb)
        snap = traceback.TracebackException(type(exc),exc,tb,capture_locals=True)
        app_frames = [(f.f_code.co_name, "bearer" in f.f_locals) for f,_ in traceback.walk_tb(tb)
                      if f.f_globals.get("__name__") == openai.__name__]
        self.assertFalse(any(bearer for _,bearer in app_frames),"credential-bearing adapter frame escaped")
        self.assertFalse(FIXTURE in "".join(snap.format()),"fixture marker appeared in diagnostics")
        self.assertEqual(exc.args, ())
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)

    async def test_R107_caller_cancellation_during_lookup_and_post(self):
        for where in ("post","read"):
            with self.subTest(stage=where):
                self.io.pause = where
                self.io.entered.clear()
                task = asyncio.create_task(self.rt.converse("cancel"))
                await asyncio.wait_for(self.io.entered.wait(),1)
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError as exc:
                    self.check_cancellation(exc)
                else:
                    self.fail("cancellation was suppressed")
                self.assertTrue(task.cancelled())
                self.io.pause = None
                await self.rt.converse("next")
                self.assertEqual([m["content"] for m in self.io.sent[-1]["input"]],["next"])
                self.rt.set_memory(MemoryMode.OFF)
                self.rt.set_memory(MemoryMode.SESSION)

    async def test_R107_dependency_cancellation_reason_is_private(self):
        for where in ("read","post"):
            with self.subTest(stage=where):
                self.io.fail = "cancel-" + where
                try:
                    await self.rt.converse("fixture")
                except asyncio.CancelledError as exc:
                    self.check_cancellation(exc)
                else:
                    self.fail("cancellation was suppressed")

    async def test_R107_timeout_or_ordinary_failure_has_safe_public_diagnostics(self):
        from aria.brain.types import Message, Request
        req = Request("aria", (Message("user","one"),))
        for where, expected in (("read",ErrorCode.CREDENTIAL),("post",ErrorCode.FAILURE),("timeout",ErrorCode.TIMEOUT)):
            with self.subTest(stage=where):
                self.io.fail = where
                self.io.pause = "post" if where=="timeout" else None
                op = self.fixture_adapter(SETTINGS,self.io,self.io,timeout=0.05)
                with self.assertNoLogs():
                    try:
                        await op.converse(req)
                    except ProviderError as exc:
                        self.assertIs(exc.code, expected)
                        self.assertIsNone(exc.__context__)
                        tb = exc.__traceback__.tb_next
                        self.assertIsNotNone(tb)
                        snap = traceback.TracebackException(type(exc),exc,tb,capture_locals=True)
                        self.assertFalse(FIXTURE in "".join(snap.format()))
                    else:
                        self.fail("fixture should fail")

    async def test_R107_shutdown_before_dispatch_and_after_handoff(self):
        for where in ("read","post"):
            io = Backend()
            rt = self.fixture_runtime(SETTINGS,credentials=io,transport=io)
            rt.start()
            io.pause = where
            task = asyncio.create_task(rt.converse("held"))
            await asyncio.wait_for(io.entered.wait(),1)
            rt.close()
            io.release.set()
            with self.assertRaises(RuntimeError):
                await asyncio.wait_for(task,1)
            self.assertEqual(len(io.sent),int(where=="post"))
            self.assertIs(rt.state.memory,MemoryMode.OFF)
