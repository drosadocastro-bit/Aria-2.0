"""Run the entire suite in the isolated venv, with local imports and an I/O tripwire."""

from pathlib import Path
import socket
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if sys.prefix == sys.base_prefix or not sys.flags.isolated:
        raise SystemExit("Use the ARIA venv with -I.")
    forbidden = []
    pair_code = getattr(socket.socketpair, "__code__", None)

    def guard(event, args):
        # Windows asyncio builds its wakeup socketpair over literal loopback.
        if (sys.platform == "win32" and event in {"socket.bind", "socket.connect"}
                and sys._getframe(1).f_code is pair_code and args[1][0] in {"127.0.0.1", "::1"}):
            return
        if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
                     "socket.sendto", "subprocess.Popen", "os.system", "os.startfile"}:
            forbidden.append(event)
            raise RuntimeError("External I/O disabled in ARIA tests.")

    sys.addaudithook(guard)
    sys.path.insert(0, str(ROOT))
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    failures = len(result.failures)
    errors = len(result.errors)
    skips = len(result.skipped)
    print(f"PASS={result.testsRun-failures-errors-skips} FAIL={failures} ERROR={errors} "
          f"SKIP={skips} blocked_external_events={len(forbidden)}")
    return int(not result.wasSuccessful() or bool(forbidden) or not result.testsRun)


if __name__ == "__main__":
    raise SystemExit(main())
