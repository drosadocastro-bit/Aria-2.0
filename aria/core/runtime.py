import asyncio
from collections.abc import Coroutine
from dataclasses import dataclass
from enum import StrEnum

from aria.brain.accounting import OfflineBudget
from aria.brain.fixture import FixtureProvider
from aria.brain.openai import OpenAIResponses, ResponsesTransport
from aria.brain.types import AccountingEvidence, Health, Message, Provider, ProviderError, Reply, Request
from aria.core.config import Capabilities, Identity, MemoryMode, ProviderName, load_identity
from aria.governance.budget import Execution
from aria.memory.session import Session
from aria.security.credentials import CredentialProvider


class Lifecycle(StrEnum):
    NEW = "new"
    RUNNING = "running"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class RuntimeState:
    lifecycle: Lifecycle
    provider: ProviderName
    health: Health
    memory: MemoryMode


class Runtime:
    def __init__(self, capabilities: Capabilities, *, credentials: CredentialProvider | None = None,
                 transport: ResponsesTransport | None = None, budget: OfflineBudget | None = None,
                 execution: Execution | None = None):
        self.identity: Identity = load_identity()
        self._capabilities = capabilities
        self._provider: Provider
        if capabilities.provider is ProviderName.FIXTURE:
            self._provider = FixtureProvider()
        else:
            self._provider = OpenAIResponses(capabilities, credentials, transport, budget=budget, execution=execution)
        self._session = Session(capabilities.memory)
        self._lifecycle = Lifecycle.NEW
        self._conversation_lock = asyncio.Lock()

    @property
    def state(self) -> RuntimeState:
        return RuntimeState(self._lifecycle, self._capabilities.provider, self._provider.health(),
                            self._session.mode)

    def start(self) -> None:
        if self._lifecycle is Lifecycle.CLOSED:
            raise RuntimeError("Runtime is closed.")
        self._lifecycle = Lifecycle.RUNNING

    def close(self) -> None:
        self._session.set_mode(MemoryMode.OFF)
        self._lifecycle = Lifecycle.CLOSED

    def set_memory(self, mode: MemoryMode) -> None:
        self._require_running()
        if mode != self._session.mode:
            self._session.set_mode(mode)

    def _require_running(self) -> None:
        if self._lifecycle is not Lifecycle.RUNNING:
            raise RuntimeError("Runtime must be running.")

    def converse(self, text: str) -> Coroutine[None, None, Reply]:
        """Bind retention at the call, even if the returned coroutine is scheduled later."""
        self._require_running()
        return self._run_turn(text, self._session.retention_grant())

    async def _run_turn(self, text: str, grant: int | None) -> Reply:
        async with self._conversation_lock:
            self._require_running()
            user = Message("user", text)
            # Validate the standalone budget before touching any credential provider.
            standalone = Request(self.identity.instructions, (user,))

            def prepare_dispatch() -> Request | None:
                if self._lifecycle is not Lifecycle.RUNNING:
                    return None
                if self._session.permits(grant):
                    return self._session.compose(standalone.instructions, user)
                return standalone

            try:
                reply = await self._provider.converse(prepare_dispatch)
            except ProviderError:
                self._require_running()
                raise
            self._require_running()
            # Budget-free replay exposes raw usage for diagnostics. Contradictions never enter history.
            if reply.accounting is not AccountingEvidence.CONTRADICTORY:
                self._session.remember(grant, user, Message("assistant", reply.text, reply.phase))
            return reply
