"""Reviewed fixed command producers. Slots are data, never returned program text."""

import hashlib
import json
from pathlib import Path

from pydantic import JsonValue

from scripts.recovery.test_cohort.models import CanaryChildSlotsV1, Role


def catalogue_digest(root: Path) -> str:
    path = root / "scripts/recovery/test_cohort/templates.py"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render_child(
    template_id: str, slots: dict[str, JsonValue], *, executable: Path, evidence_root: Path
) -> tuple[CanaryChildSlotsV1, Role, tuple[str, ...]]:
    if template_id != "canary-child-v1":
        raise ValueError("unregistered command template")
    parsed = CanaryChildSlotsV1.model_validate(slots)
    if not parsed.marker.is_absolute() or not parsed.marker.resolve().is_relative_to(
        evidence_root.resolve()
    ):
        raise ValueError("marker escapes the admitted evidence scope")
    if parsed.marker.exists() or parsed.marker.is_symlink():
        raise ValueError("marker must be fresh")
    operations = {
        "fast": "",
        "normal": "",
        "close-public": "os.close(n.context()['fds'][3]); ",
        "dup-public": (
            "d=os.dup(n.context()['fds'][3]); os.close(n.context()['fds'][3]); os.close(d); "
        ),
        "preexec-stall": "",
        "reject-startup": "",
        "fork-exec": "",
    }
    body = (
        "import os,time,json; from pathlib import Path; import _novcheck_cohort_native as n; "
        "extra=os.environ.get('NOVCHECK_CANARY_EXTRA_FD'); "
        "os.write(int(extra),b'ORIGINAL_PASS_FDS') if extra is not None else None; "
        + operations[parsed.mode]
        + f"Path({str(parsed.marker)!r}).write_text("
        + "json.dumps({'pid':os.getpid(),'sid':os.getsid(0)})); "
        + f"time.sleep({parsed.delay_ms / 1000!r}); print('BIRTH_OK')"
    )
    if parsed.mode == "fork-exec":
        body = (
            "import os,json; from pathlib import Path; "
            "child=os.fork(); "
            f"Path({str(parsed.marker)!r}).write_text("
            "json.dumps({'pid':os.getpid(),'child':child})); "
            "os._exit(0) if child else None; os.setsid(); "
            "os.execve('/bin/sleep',['/bin/sleep','.5'],{'PATH':'/usr/bin:/bin'})"
        )
    return parsed, Role.GUARD_PROBE, (str(executable), "-B", "-c", body)


def command_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
