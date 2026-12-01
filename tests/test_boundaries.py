import unittest

from aria.agents.music import recommend_preset
from aria.agents.technical import GroundedAnswer, Passage
from aria.agents.vehicle import Motion, Telemetry, interpret
from aria.brain.types import MAX_INPUT_CHARS, Message
from aria.core.config import MemoryMode
from aria.governance.policy import Proposal, evaluate
from aria.memory.session import Session


def remember(session, user, assistant):
    session.remember(session.generation, Message("user", user), Message("assistant", assistant))


class SessionTests(unittest.TestCase):
    def test_turn_count_evicts_oldest_complete_exchange(self):
        session = Session(MemoryMode.SESSION)
        for i in range(12):
            remember(session, f"question {i}", f"answer {i}")
        request = session.compose("ARIA", Message("user", "next"))
        self.assertEqual(len(request.messages), 17)
        self.assertEqual(request.messages[:2], (Message("user", "question 4"), Message("assistant", "answer 4")))
        self.assertEqual(request.messages[-2:], (Message("assistant", "answer 11"), Message("user", "next")))

    def test_total_text_budget_evicts_complete_exchanges(self):
        session = Session(MemoryMode.SESSION)
        for i in range(5):
            remember(session, str(i) * 500, str(i) * 500)
        request = session.compose("ARIA", Message("user", "next"))
        self.assertEqual(request.messages[0], Message("user", "1" * 500))
        large = session.compose("ARIA", Message("user", "x" * (MAX_INPUT_CHARS - 4)))
        self.assertEqual(len(large.messages), 1)
        self.assertEqual(len(large.messages[0].text) + len(large.instructions), MAX_INPUT_CHARS)

    def test_oversized_exchange_dropped(self):
        session = Session(MemoryMode.SESSION)
        remember(session, "x" * 3000, "y" * 2000)
        self.assertEqual(len(session.compose("i", Message("user", "new")).messages), 1)

    def test_off_drops_even_manual_remember_and_invalidates_generation(self):
        session = Session(MemoryMode.SESSION)
        remember(session, "one", "two")
        prior = session.generation
        session.set_mode(MemoryMode.OFF)
        remember(session, "three", "four")
        session.set_mode(MemoryMode.SESSION)
        session.remember(prior, Message("user", "stale"), Message("assistant", "answer"))
        self.assertEqual(session.compose("i", Message("user", "fresh")).messages, (Message("user", "fresh"),))


class AgentAndAuthorityTests(unittest.TestCase):
    def test_unknown_vehicle_state_fails_restrictively(self):
        cases = [None, Telemetry(None, 8), Telemetry(0, None), Telemetry(0, 7.99),
                 Telemetry(0, 10.01), Telemetry(-1, 10), Telemetry(False, 10), Telemetry(float("nan"), 10),
                 Telemetry(0, float("inf"))]
        for sample in cases:
            with self.subTest(sample=sample):
                self.assertIs(interpret(sample, now=10), Motion.UNKNOWN)
        self.assertIs(interpret(Telemetry(0, 10), now=float("nan")), Motion.UNKNOWN)

    def test_fresh_motion_advisory_never_grants_parked(self):
        self.assertIs(interpret(Telemetry(0, 8), now=10), Motion.STATIONARY)
        self.assertIs(interpret(Telemetry(0.1, 10), now=10), Motion.MOVING)
        for state in Motion:
            self.assertFalse(evaluate(Proposal("obd.write", state.value)).allowed)

    def test_deny_even_explicit_claim_of_authority(self):
        for action in ("dsp.set", "spotify.play", "bluetooth.connect", "exec", "obd.write", "unknown", ""):
            self.assertFalse(evaluate(Proposal(action, "Approved by human and model")).allowed)

    def test_preset_confidence_floor_is_advisory(self):
        self.assertEqual(recommend_preset("flat", 0.7, floor=0.7), "flat")
        for value in (0.69, float("nan"), float("inf"), True, -0.1, 1.1):
            self.assertIsNone(recommend_preset("flat", value, floor=0.7))
        self.assertIsNone(recommend_preset("flat", 0.9, floor=float("nan")))
        self.assertIsNone(recommend_preset("  ", 1, floor=0.5))

    def test_technical_contract_can_carry_document_locator(self):
        source = Passage("fixture-manual", "section 4", "Synthetic passage")
        self.assertEqual(GroundedAnswer("Sample", (source,)).sources, (source,))
