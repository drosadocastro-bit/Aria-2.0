"""Test controls for governed replay. The event loop and SQLite ledger remain real."""
import asyncio
from asyncio import base_events
from contextlib import asynccontextmanager, contextmanager
import logging
import math
from pathlib import Path
from unittest.mock import patch


class ProviderClock:
    """Only the adapter sees this clock. Its real asyncio timeout is armed at the barrier."""

    CancelledError = asyncio.CancelledError

    def __init__(self):
        self.now = 0.0
        self.deadline = None
        self.timer = asyncio.timeout(None)

    def get_running_loop(self):
        return self

    def time(self):
        return self.now

    def timeout_at(self, deadline):
        self.deadline = deadline
        return self.timer

    def expire(self):
        if self.deadline is None:
            raise AssertionError("Adapter did not enter its timeout context")
        self.now = self.deadline
        self.timer.reschedule(asyncio.get_running_loop().time())

    def install(self):
        return patch("aria.brain.openai.asyncio", self)


@asynccontextmanager
async def at_barrier(operation, entered):
    """Race the operation against its fixture signal, with a separate wall-clock watchdog."""
    task = asyncio.create_task(operation)
    try:
        async with asyncio.timeout(20) as watchdog:
            done, _ = await asyncio.wait((entered, task), return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                await task  # Surface the actual early exception.
                raise AssertionError("Operation returned before the test could act at the barrier")
            yield task
        if watchdog.expired():
            raise AssertionError("Test watchdog expired while exercising the provider")
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if not entered.done():
            entered.cancel()


class _Records(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


@contextmanager
def capture_diagnostics():
    logger = logging.getLogger()
    previous_level = logger.level
    handler = _Records()
    logger.addHandler(handler)
    try:
        logger.setLevel(logging.DEBUG)
        yield handler.records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        handler.close()


def check_diagnostics(records, private_values):
    for record in records:
        # Formatting alone can hide arguments. Inspect the original fields and exception chain too.
        details = [record.getMessage(), repr(vars(record))]
        if record.exc_info:
            details.append(logging.Formatter().formatException(record.exc_info))
        if any(value in part for value in private_values for part in details):
            raise AssertionError("Private fixture value in diagnostic record")
        args = record.args
        if not (
            record.name == "asyncio" and record.levelno == logging.WARNING
            and Path(record.pathname) == Path(base_events.__file__) and record.funcName == "_run_once"
            and record.msg == "Executing %s took %.3f seconds"
            and isinstance(args, tuple) and len(args) == 2
            and isinstance(args[0], str) and args[0].startswith("<Task ") and args[0].endswith(">")
            and type(args[1]) is float and math.isfinite(args[1]) and args[1] >= 0
            and not (record.exc_info or record.exc_text or record.stack_info)
        ):
            raise AssertionError("Unexpected diagnostic record")
