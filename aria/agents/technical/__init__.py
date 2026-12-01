"""Grounded technical-assistance contract. The corpus and retriever are future dependencies."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Passage:
    document_id: str
    locator: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class GroundedAnswer:
    text: str
    sources: tuple[Passage, ...]


class TechnicalAgent(Protocol):
    def retrieve(self, query: str, limit: int) -> tuple[Passage, ...]: ...
    def answer(self, question: str, evidence: tuple[Passage, ...]) -> GroundedAnswer | None: ...
