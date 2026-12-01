import argparse
import asyncio
import json
from pathlib import Path
import sys
from typing import TextIO

from aria.brain.types import MAX_INPUT_CHARS, ErrorCode, ProviderError
from aria.core.config import Capabilities, ConfigError, MemoryMode
from aria.core.runtime import Runtime


def printable(text: str) -> str:
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text)


async def terminal(runtime: Runtime, source: TextIO, sink: TextIO, *, diagnostics: TextIO | None = None) -> None:
    runtime.start()
    try:
        print(f"{runtime.identity.name} | {runtime.state.provider.value} | {runtime.state.health.value}",
              file=sink)
        print("/memory off  /memory session  /status  /quit", file=sink)
        while True:
            print("> ", end="", file=sink, flush=True)
            line = source.readline(MAX_INPUT_CHARS + 2)
            if not line:
                break
            if len(line.rstrip("\r\n")) > MAX_INPUT_CHARS:
                while line and not line.endswith("\n"):
                    line = source.readline(MAX_INPUT_CHARS + 2)
                print("invalid_input", file=sink)
                continue
            text = line.strip()
            if not text:
                continue
            if text == "/quit":
                break
            if text in ("/memory off", "/memory session"):
                runtime.set_memory(MemoryMode(text.split()[1].upper()))
                print(f"Memory {runtime.state.memory.value}", file=sink)
            elif text == "/status":
                state = runtime.state
                print(f"{state.lifecycle} | {state.provider} | {state.health} | memory {state.memory}", file=sink)
            elif text.startswith("/"):
                print("Unknown command.", file=sink)
            else:
                try:
                    answer = await runtime.converse(text)
                    print(printable(answer.text), file=sink)
                except ProviderError as exc:
                    code = exc.code.value if type(exc.code) is ErrorCode else ErrorCode.FAILURE.value
                    if diagnostics is not None:
                        print(json.dumps({"event":"provider_error","code":code}), file=diagnostics)
                    print(f"Request failed ({code}).", file=sink)
                except asyncio.CancelledError:
                    if diagnostics is not None:
                        print(json.dumps({"event":"provider_cancelled"}), file=diagnostics)
                    raise
    finally:
        runtime.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="ARIA terminal")
    parser.add_argument("--config", type=Path, help="Operator capability TOML")
    args = parser.parse_args()
    try:
        capabilities = Capabilities.load(args.config) if args.config else Capabilities()
        asyncio.run(terminal(Runtime(capabilities), sys.stdin, sys.stdout))
    except (ConfigError, KeyboardInterrupt, EOFError) as exc:
        if isinstance(exc, ConfigError):
            print(str(exc), file=sys.stderr)
            return 2
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
