"""Process-level development I/O guard, not an OS/adversarial security claim."""
import os
import sys
from pathlib import Path
from common import PLAN, VAULT

BLOCKED = []

def install():
    vault, plan = os.path.normcase(str(VAULT.resolve())), os.path.normcase(str(PLAN.resolve()))
    def audit(event, args):
        if event in ('open', 'os.listdir', 'os.scandir') and args and isinstance(args[0], (str, bytes, os.PathLike)):
            p = os.path.normcase(str(Path(os.fsdecode(args[0])).resolve()))
            if p == plan or p == vault or p.startswith(vault + os.sep):
                BLOCKED.append({'event': event, 'reason': 'heldout_or_full_plan_denied'})
                raise PermissionError('Held-out data/labels are inaccessible in development workflow')
        if event in ('subprocess.Popen', 'os.system', 'os.startfile', 'socket.connect'):
            raise PermissionError('Offline development workflow forbids external processes/network')
    sys.addaudithook(audit)
