"""Read-only, synthetic telemetry interpretation. No state confers actuation authority."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class Motion(StrEnum):
    UNKNOWN = "unknown"
    MOVING = "moving"
    STATIONARY = "stationary"


@dataclass(frozen=True, slots=True)
class Telemetry:
    speed_kph: float | None
    observed_at: float | None  # Monotonic seconds from the same clock as now.


def interpret(sample: Telemetry | None, *, now: float) -> Motion:
    if not isinstance(sample, Telemetry):
        return Motion.UNKNOWN
    for value in (sample.speed_kph, sample.observed_at, now):
        if type(value) not in (int, float) or not 0 <= value <= 1e12:
            return Motion.UNKNOWN
    if not 0 <= now - sample.observed_at <= 2:
        return Motion.UNKNOWN
    return Motion.MOVING if sample.speed_kph > 0 else Motion.STATIONARY


class VehicleAgent(Protocol):
    def read_telemetry(self) -> Telemetry | None: ...
    def interpret(self, sample: Telemetry | None, *, now: float) -> Motion: ...
    def diagnostics(self, sample: Telemetry) -> tuple[str, ...]: ...
