"""Music advisory interface. No device or media service access."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class AudioFeatures:
    tempo_bpm: float
    spectral_centroid_hz: float


@dataclass(frozen=True, slots=True)
class GenreEstimate:
    name: str
    confidence: float


class MusicAgent(Protocol):
    def analyze(self, samples: tuple[float, ...], sample_rate_hz: int) -> AudioFeatures: ...
    def classify(self, features: AudioFeatures) -> GenreEstimate: ...
    def recommend_eq(self, genre: GenreEstimate) -> str | None: ...


def recommend_preset(preset: str, confidence: float, *, floor: float) -> str | None:
    """Adapted from Project-Aria auto_eq.enforce_confidence_floor. See docs/THIRD_PARTY.md."""
    for value in (confidence, floor):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            return None
    if not isinstance(preset, str) or not preset.strip() or confidence < floor:
        return None
    return preset
