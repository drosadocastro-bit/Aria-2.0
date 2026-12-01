"""Operator-owned settings. Read only the chosen, non-secret TOML file."""

from dataclasses import dataclass, fields
from enum import StrEnum
from importlib.resources import files
from pathlib import Path
import tomllib


class ConfigError(ValueError):
    pass


class MemoryMode(StrEnum):
    OFF = "OFF"
    SESSION = "SESSION"


class ProviderName(StrEnum):
    FIXTURE = "fixture"
    OPENAI = "openai"


@dataclass(frozen=True, slots=True)
class Identity:
    name: str
    organization: str
    instructions: str

    def __post_init__(self):
        for value in (self.name, self.organization, self.instructions):
            if not isinstance(value, str) or not value.strip() or len(value) > 512:
                raise ConfigError("Invalid identity field.")


def load_identity() -> Identity:
    try:
        with files("aria.core").joinpath("identity.toml").open("rb") as stream:
            return Identity(**tomllib.load(stream))
    except (OSError, ValueError, TypeError):
        pass
    raise ConfigError("Invalid or missing ARIA identity.")


@dataclass(frozen=True, slots=True)
class Capabilities:
    provider: ProviderName = ProviderName.FIXTURE
    cloud_authorized: bool = False
    memory: MemoryMode = MemoryMode.OFF
    persistent_memory: bool = False
    voice: bool = False
    agent_execution: bool = False
    external_actions: bool = False

    def __post_init__(self):
        if not isinstance(self.provider, ProviderName) or not isinstance(self.memory, MemoryMode):
            raise ConfigError("Unsupported provider or memory mode.")
        if type(self.cloud_authorized) is not bool:
            raise ConfigError("Cloud authorization must be a boolean.")
        for flag in (self.persistent_memory, self.voice, self.agent_execution, self.external_actions):
            if flag is not False:
                raise ConfigError("Requested capability requires a later acceptance gate.")

    @classmethod
    def load(cls, path: Path) -> "Capabilities":
        try:
            with path.open("rb") as stream:
                document = tomllib.load(stream)
            if set(document) != {"capabilities"}:
                raise ConfigError("Expected a capabilities table.")
            values = document["capabilities"]
            if not isinstance(values, dict) or set(values) - {f.name for f in fields(cls)}:
                raise ConfigError("Unknown capability setting.")
            return cls(**(values | {
                "provider": ProviderName(values.get("provider", ProviderName.FIXTURE)),
                "memory": MemoryMode(values.get("memory", MemoryMode.OFF)),
            }))
        except (OSError, TypeError, ValueError):
            pass
        raise ConfigError("Invalid or unreadable capabilities file.")
