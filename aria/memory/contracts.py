"""Future, ARIA-owned storage and proposal interfaces. No backend is registered."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class EvidenceRef:
    record_id: str
    policy_revision: int


@dataclass(frozen=True)
class MemoryRecord:
    ref: EvidenceRef
    text: str


@dataclass(frozen=True)
class Candidate:
    description: str
    sources: tuple[EvidenceRef, ...]


class EpisodicStore(Protocol):
    def append(self, record: MemoryRecord) -> None: ...
    def lookup(self, ref: EvidenceRef) -> MemoryRecord | None: ...
    def forget(self, ref: EvidenceRef) -> None: ...


class CompactStore(Protocol):
    def submit_candidate(self, summary: Candidate) -> None: ...
    def pending(self, limit: int) -> tuple[Candidate, ...]: ...


class AssociativeGraph(Protocol):
    def neighbors(self, ref: EvidenceRef, limit: int) -> tuple[EvidenceRef, ...]: ...


class DecayPolicy(Protocol):
    def propose(self, records: tuple[MemoryRecord, ...], limit: int) -> tuple[Candidate, ...]: ...


class Dreaming(Protocol):
    def hypothesize(self, records: tuple[MemoryRecord, ...], limit: int) -> tuple[Candidate, ...]: ...


class BoundedRSI(Protocol):
    def propose_change(self, evidence: tuple[EvidenceRef, ...], budget: int) -> Candidate | None: ...
