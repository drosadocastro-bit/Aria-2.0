"""Closed, data-only simulation of one direct Responses endpoint. Contains no network client."""
import json
from dataclasses import dataclass, field

from aria.security.credentials import Service

ENDPOINT = "https://api.openai.com/v1/responses"
MAX_RESPONSE_BYTES = 65_536
MAX_REQUEST_BYTES = 32_768


def _invalid_constant(_):
    raise ValueError("Non-finite JSON value.")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate receipt field.")
        result[key] = value
    return result


@dataclass(slots=True, repr=False)
class ReplayExchange:
    body: bytes
    status: int = 200
    reads: int = field(default=0, init=False)
    posts: int = field(default=0, init=False)

    async def read(self, service: Service) -> str:
        if service is not Service.OPENAI:
            raise ValueError("Unsupported credential scope.")
        self.reads += 1
        return "aria-offline-replay-sentinel"

    async def post(self, url, *, bearer, payload, timeout):
        if type(url) is not str or url != ENDPOINT:
            raise ValueError("Unsupported destination.")
        if len(json.dumps(payload,ensure_ascii=False).encode("utf-8")) > MAX_REQUEST_BYTES:
            raise ValueError("Request exceeds byte limit.")
        self.posts += 1
        if type(self.status) is not int or self.status != 200:
            raise ValueError("Unsuccessful HTTP status.")
        if type(self.body) is not bytes or len(self.body) > MAX_RESPONSE_BYTES:
            raise ValueError("Invalid response bytes.")
        return json.loads(self.body.decode("utf-8"),object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant)
