"""Attach historical mock behavior to the two methods of the shipped offline replay.

Only the exact replay instance reaches the production composition check. All method
patches are confined to the current unittest and restore the original implementation.
"""
import unittest
from unittest.mock import patch

from aria.brain.openai import OpenAIResponses
from aria.brain.replay import ReplayExchange
from aria.core.runtime import Runtime


class WiredFixtureCase(unittest.IsolatedAsyncioTestCase):
    def _pair(self, key, wire):
        if key is None or wire is None:
            return key, wire
        if not hasattr(self, "_bindings"):
            self._bindings = {}
            raw_read, raw_post = ReplayExchange.read, ReplayExchange.post

            async def read(exchange, service):
                deps = self._bindings.get(id(exchange))
                if deps is None:
                    return await raw_read(exchange, service)
                return await deps[1].read(service)

            async def post(exchange, url, **kwargs):
                deps = self._bindings.get(id(exchange))
                if deps is None:
                    return await raw_post(exchange, url, **kwargs)
                return await deps[2].post(url, **kwargs)

            self.enterContext(patch.object(ReplayExchange, "read", read))
            self.enterContext(patch.object(ReplayExchange, "post", post))
        pair = ReplayExchange(b"{}")
        self._bindings[id(pair)] = (pair, key, wire)
        return pair, pair

    def fixture_adapter(self, capabilities, credentials=None, transport=None, **options):
        key, wire = self._pair(credentials, transport)
        return OpenAIResponses(capabilities, key, wire, **options)

    def fixture_runtime(self, capabilities, *, credentials=None, transport=None, **options):
        key, wire = self._pair(credentials, transport)
        return Runtime(capabilities, credentials=key, transport=wire, **options)
