"""Verify this revision's complete suite in a disposable environment."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import venv

ROOT = Path(__file__).resolve().parents[1]
COUNT = 113


def main():
    with tempfile.TemporaryDirectory(prefix="aria-offline-") as directory:
        venv.EnvBuilder(with_pip=False).create(directory)
        executable = Path(directory) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        keys = ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")
        environment = {key: os.environ[key] for key in keys if key in os.environ}
        run = subprocess.run(
            [str(executable), "-I", "-B", "tests/run_offline.py"],
            cwd=ROOT, env=environment, text=True, stdout=subprocess.PIPE,
        )
        print(run.stdout, end="")
        expected = f"PASS={COUNT} FAIL=0 ERROR=0 SKIP=0 blocked_external_events=0"
        if run.returncode:
            return run.returncode
        if run.stdout.splitlines() != [expected]:
            print("Offline suite count or I/O tripwire disagrees with this revision.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
