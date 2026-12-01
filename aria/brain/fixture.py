from aria.brain.types import (
    MAX_OUTPUT_CHARS, ErrorCode, Health, ProviderError, Reply, RequestSource, dispatch_request,
)


class FixtureProvider:
    def health(self) -> Health:
        return Health.LOCAL_READY

    async def converse(self, request: RequestSource) -> Reply:
        current = dispatch_request(request)
        if current is None:
            raise ProviderError(ErrorCode.UNAVAILABLE)
        turn = (len(current.messages) + 1) // 2
        text = f"[fixture turn {turn}] {current.messages[-1].text}"
        return Reply(text[:MAX_OUTPUT_CHARS])
