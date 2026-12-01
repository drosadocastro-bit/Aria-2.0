from enum import StrEnum
from typing import Protocol


class Service(StrEnum):
    OPENAI = "aria/openai"


class CredentialProvider(Protocol):
    async def read(self, service: Service) -> str | None:
        """Resolve an ARIA-scoped secret within one authorized call."""
        ...
