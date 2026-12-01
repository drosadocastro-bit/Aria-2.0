from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Proposal:
    action: str
    rationale: str


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    reason: str


def evaluate(proposal: Proposal) -> Decision:
    """The bootstrap has zero external-action grants and no dispatcher."""
    return Decision(False, "No external actions are authorized during bootstrap.")
