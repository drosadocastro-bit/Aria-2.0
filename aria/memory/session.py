from collections import deque

from aria.brain.types import MAX_INPUT_CHARS, MAX_MESSAGES, Message, ProviderError, ErrorCode, Request
from aria.core.config import MemoryMode


class Session:
    """Retain complete exchanges under both a turn budget and a text budget."""

    def __init__(self, mode: MemoryMode):
        self._turns: deque[tuple[Message, Message]] = deque(maxlen=MAX_MESSAGES // 2)
        self._generation = 0
        self.set_mode(mode)

    @property
    def mode(self) -> MemoryMode:
        return self._mode

    @property
    def generation(self) -> int:
        return self._generation

    def set_mode(self, mode: MemoryMode) -> None:
        if not isinstance(mode, MemoryMode):
            raise ValueError("Invalid session mode.")
        self.clear()
        self._mode = mode

    def clear(self) -> None:
        self._turns.clear()
        self._generation += 1

    def retention_grant(self) -> int | None:
        return self._generation if self._mode is MemoryMode.SESSION else None

    def permits(self, grant: int | None) -> bool:
        return grant is not None and grant == self.retention_grant()

    def compose(self, instructions: str, current: Message) -> Request:
        budget = MAX_INPUT_CHARS - len(instructions) - len(current.text)
        if budget < 0:
            raise ProviderError(ErrorCode.INPUT)
        context: deque[Message] = deque()
        for user, assistant in reversed(self._turns):
            budget -= len(user.text) + len(assistant.text)
            if budget < 0:
                break
            context.extendleft((assistant, user))
        return Request(instructions, (*context, current))

    def remember(self, generation: int | None, user: Message, assistant: Message) -> None:
        if not self.permits(generation):
            return
        self._turns.append((user, assistant))
        size = sum(len(m.text) for pair in self._turns for m in pair)
        while size > MAX_INPUT_CHARS:
            size -= sum(len(m.text) for m in self._turns.popleft())
