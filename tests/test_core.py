import asyncio
from importlib import import_module
from io import StringIO
from pathlib import Path
import pkgutil
from tempfile import TemporaryDirectory
import unittest
from tests.fixture_binding import WiredFixtureCase
from unittest.mock import AsyncMock

import aria
from aria.__main__ import terminal
from aria.brain.types import MAX_INPUT_CHARS, ErrorCode, Health, ProviderError
from aria.core.config import Capabilities, ConfigError, MemoryMode, ProviderName, load_identity
from aria.core.runtime import Lifecycle, Runtime
from aria.memory import contracts

ROOT = Path(__file__).resolve().parents[1]


class ConfigurationTests(unittest.TestCase):
    def test_all_packages_import_from_new_tree(self):
        modules = list(pkgutil.walk_packages(aria.__path__, "aria."))
        for module in modules:
            self.assertTrue(Path(import_module(module.name).__file__).resolve().is_relative_to(ROOT / "aria"))
        self.assertTrue({"aria.voice", "aria.agents.music", "aria.agents.vehicle", "aria.agents.technical",
                         "aria.security.credentials", "aria.governance.policy"} <= {m.name for m in modules})

    def test_identity_and_capability_configuration(self):
        self.assertEqual((load_identity().name, load_identity().organization), ("ARIA", "Nova Labs Research"))
        self.assertEqual(Capabilities.load(ROOT / "config/aria.toml"), Capabilities())
        self.assertEqual(Capabilities().memory, MemoryMode.OFF)
        self.assertFalse(Capabilities().cloud_authorized)

    def test_invalid_settings_fail_closed(self):
        cases = ['cloud_authorized = "false"', 'provider = "other"', 'memory = "DISK"',
                 'credential = "fixture"', 'persistent_memory = true', 'voice = true',
                 'agent_execution = true', 'external_actions = true', 'memory =']
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bad.toml"
            for option in cases:
                with self.subTest(option=option):
                    path.write_text("[capabilities]\n" + option, encoding="utf-8")
                    with self.assertRaises(ConfigError):
                        Capabilities.load(path)
            path.write_text("[identity]\nname='other'", encoding="utf-8")
            with self.assertRaises(ConfigError):
                Capabilities.load(path)
        with self.assertRaises(ConfigError):
            Capabilities(cloud_authorized=1)

    def test_own_contracts_are_interfaces_only(self):
        for interface in [contracts.EpisodicStore, contracts.CompactStore, contracts.AssociativeGraph,
                          contracts.DecayPolicy, contracts.Dreaming, contracts.BoundedRSI]:
            self.assertEqual(interface.__module__, "aria.memory.contracts")
            with self.assertRaises(TypeError):
                interface()
        self.assertEqual(contracts.Candidate("fixture", (contracts.EvidenceRef("synthetic", 1),)).sources[0]
                         .policy_revision, 1)


class RuntimeTests(WiredFixtureCase):
    async def test_start_close_and_rejection_after_shutdown(self):
        runtime = Runtime(Capabilities(memory=MemoryMode.SESSION))
        with self.assertRaises(RuntimeError):
            await runtime.converse("before start")
        runtime.start()
        runtime.start()
        self.assertIs(runtime.state.health, Health.LOCAL_READY)
        self.assertIs(runtime.state.lifecycle, Lifecycle.RUNNING)
        self.assertIn("turn 1", (await runtime.converse("alice")).text)
        self.assertIn("turn 2", (await runtime.converse("bob")).text)
        runtime.close()
        runtime.close()
        self.assertIs(runtime.state.memory, MemoryMode.OFF)
        self.assertIs(runtime.state.lifecycle, Lifecycle.CLOSED)
        with self.assertRaises(RuntimeError):
            await runtime.converse("after close")
        with self.assertRaises(RuntimeError):
            runtime.start()

    async def test_terminal_commands_eof_and_no_action_from_text(self):
        text = "/memory session\none\n/status\ntwo\n/memory off\nthree\n/exec\n"
        runtime, sink = Runtime(Capabilities()), StringIO()
        await terminal(runtime, StringIO(text), sink)
        transcript = sink.getvalue()
        for expected in ("ARIA | fixture", "memory SESSION", "turn 2] two", "turn 1] three", "Unknown command"):
            self.assertIn(expected, transcript)
        self.assertIs(runtime.state.lifecycle, Lifecycle.CLOSED)

    async def test_terminal_bounds_and_escape_characters(self):
        runtime, sink = Runtime(Capabilities()), StringIO()
        await terminal(runtime, StringIO("x" * (MAX_INPUT_CHARS * 3) + "\na\x1bb\n/quit\n"), sink)
        self.assertEqual(sink.getvalue().count("invalid_input"), 1)
        self.assertNotIn("\x1b", sink.getvalue())
        self.assertIn("a b", sink.getvalue())

    async def test_off_clears_and_prevents_future_retention(self):
        runtime = Runtime(Capabilities(memory=MemoryMode.SESSION))
        runtime.start()
        await runtime.converse("old")
        runtime.set_memory(MemoryMode.OFF)
        for _ in range(2):
            self.assertIn("turn 1", (await runtime.converse("volatile")).text)
        runtime.set_memory(MemoryMode.SESSION)
        self.assertIn("turn 1", (await runtime.converse("new")).text)
        runtime.close()

    async def test_unwired_or_disabled_cloud_never_falls_back(self):
        for authorized, failure in [(False, "cloud_disabled"), (True, "unavailable")]:
            runtime = Runtime(Capabilities(provider=ProviderName.OPENAI, cloud_authorized=authorized))
            sink = StringIO()
            await terminal(runtime, StringIO("first\nsecond\n/quit\n"), sink)
            self.assertEqual(sink.getvalue().count(f"Request failed ({failure})"), 2)
            self.assertNotIn("[fixture", sink.getvalue())

    async def test_interrupted_terminal_clears_session(self):
        class InterruptedInput(StringIO):
            def readline(self, size=-1):
                raise KeyboardInterrupt

        runtime = Runtime(Capabilities(memory=MemoryMode.SESSION))
        with self.assertRaises(KeyboardInterrupt):
            await terminal(runtime, InterruptedInput(), StringIO())
        self.assertIs(runtime.state.lifecycle, Lifecycle.CLOSED)
        self.assertIs(runtime.state.memory, MemoryMode.OFF)

    async def test_failed_exchange_is_absent_from_next_request(self):
        credentials, transport = AsyncMock(), AsyncMock()
        credentials.read.return_value = "fixture-only"
        transport.post.side_effect = [OSError("failed"),
            {"model": "gpt-6-luna", "status": "completed", "output": [{"type": "message", "role": "assistant", "status": "completed",
             "content": [{"type": "output_text", "text": "ok"}]}]}]
        runtime = self.fixture_runtime(Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION),
                          credentials=credentials, transport=transport)
        runtime.start()
        with self.assertRaises(ProviderError):
            await runtime.converse("failed input")
        await runtime.converse("fresh input")
        self.assertEqual(transport.post.await_args.kwargs["payload"]["input"],
                         [{"role": "user", "content": "fresh input"}])
        runtime.close()

    async def test_empty_and_over_budget_input_rejected(self):
        runtime = Runtime(Capabilities())
        runtime.start()
        for value in [" ", "x" * MAX_INPUT_CHARS]:
            with self.assertRaises(ProviderError) as ctx:
                await runtime.converse(value)
            self.assertIs(ctx.exception.code, ErrorCode.INPUT)

    async def test_memory_epoch_invalidates_pending_exchange(self):
        entered, release = asyncio.Event(), asyncio.Event()
        sent = []

        async def post(url, *, bearer, payload, timeout):
            sent.append(payload)
            entered.set()
            await release.wait()
            return {"model": "gpt-6-luna", "status": "completed", "output": [{"type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "ok"}]}]}

        transport = AsyncMock()
        transport.post.side_effect = post
        creds = AsyncMock()
        creds.read.return_value = "fixture-only"
        runtime = self.fixture_runtime(Capabilities(ProviderName.OPENAI, True, MemoryMode.SESSION),
                          credentials=creds, transport=transport)
        runtime.start()
        pending = asyncio.create_task(runtime.converse("retire"))
        await asyncio.wait_for(entered.wait(), 1)
        runtime.set_memory(MemoryMode.OFF)
        runtime.set_memory(MemoryMode.SESSION)
        release.set()
        await pending
        await runtime.converse("fresh")
        self.assertEqual(sent[-1]["input"], [{"role": "user", "content": "fresh"}])
        runtime.close()
