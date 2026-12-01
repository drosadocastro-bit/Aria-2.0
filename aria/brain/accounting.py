"""Volatile reservation of synthetic cost units on a single owning event loop."""
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from aria.brain.types import OUTPUT_TOKENS, Reply, Usage, settlement_usage


# Conservative cap for the selected Luna model, including hidden input overhead.
LUNA_CONTEXT_TOKENS = 1_050_000


@dataclass(frozen=True, slots=True)
class UnitRates:
    """Integer units per token in one caller-supplied test schedule."""
    ordinary_input: int
    cached_input: int
    write_30m: int
    write_12h: int
    output: int

    def __post_init__(self):
        for rate in (self.ordinary_input, self.cached_input, self.write_30m, self.write_12h, self.output):
            if type(rate) is not int or rate < 0:
                raise ValueError("Invalid unit rate.")

    def upper_bound(self) -> int:
        peak = max(self.ordinary_input, self.cached_input, self.write_30m, self.write_12h)
        return peak * LUNA_CONTEXT_TOKENS + self.output * OUTPUT_TOKENS

    def estimate(self, usage: Usage) -> int:
        if usage.ttl_30m_tokens is None:
            writes = usage.cache_write_tokens * max(self.write_30m, self.write_12h)
        else:
            writes = usage.ttl_30m_tokens * self.write_30m + usage.ttl_12h_tokens * self.write_12h
        return (usage.ordinary_input_tokens * self.ordinary_input + usage.cached_tokens * self.cached_input
                + writes + usage.output_tokens * self.output)


@dataclass(slots=True)
class _Receipt:
    _reply: Reply | None = None

    @property
    def usage(self) -> Usage | None:
        return settlement_usage(self._reply) if self._reply is not None else None

    def _confirm(self, reply: Reply):
        self._reply = reply


class OfflineBudget:
    """A fixed mock budget. An unconfirmed handoff consumes its entire reservation."""
    def __init__(self, *, limit_units: int, rates: UnitRates):
        if type(limit_units) is not int or limit_units < 0 or not isinstance(rates, UnitRates):
            raise ValueError("Invalid offline budget.")
        self._rates = rates
        self._remaining = limit_units
        self._held = 0

    @property
    def available_units(self) -> int:
        return self._remaining

    @property
    def held_units(self) -> int:
        return self._held

    @contextmanager
    def reservation(self) -> Iterator[_Receipt | None]:
        cap = self._rates.upper_bound()
        if self._remaining < cap:
            yield None
            return
        self._remaining -= cap
        self._held += cap
        receipt = _Receipt()
        yield receipt
        # On an exception, cancellation or absent receipt the reservation stays held.
        usage = receipt.usage
        if usage is not None:
            charge = self._rates.estimate(usage)
            if charge > cap:
                raise ValueError("Receipt exceeds reserved exposure.")
            self._remaining += cap - charge
            self._held -= cap
