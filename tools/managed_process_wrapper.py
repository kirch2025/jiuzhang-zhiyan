from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        "utf-8",
    )
    temporary.replace(path)


def read_stop_reason(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text("utf-8-sig"))
        return str(payload.get("reason") or "manual_stop")
    except (OSError, ValueError):
        return "manual_stop"


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Run a managed child and persist exact exit evidence"
    )
    result.add_argument("--service", required=True)
    result.add_argument("--heartbeat", required=True, type=Path)
    result.add_argument("--exit-record", required=True, type=Path)
    result.add_argument("--stop-request", required=True, type=Path)
    result.add_argument("command", nargs=argparse.REMAINDER)
    return result


def main() -> int:
    args = parser().parse_args()
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise SystemExit("managed child command is required")

    started_at = utc_now()
    child: subprocess.Popen[bytes] | None = None
    exit_code = 127
    reason = "launch_failed"
    error: str | None = None
    try:
        child = subprocess.Popen(command)
        while True:
            exit_code = child.poll()
            if exit_code is not None:
                break
            write_json(
                args.heartbeat,
                {
                    "service": args.service,
                    "state": "running",
                    "wrapper_pid": os.getpid(),
                    "child_pid": child.pid,
                    "started_at_utc": started_at,
                    "updated_at_utc": utc_now(),
                },
            )
            time.sleep(2)
        reason = read_stop_reason(args.stop_request) or "process_exited"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        exited_at = utc_now()
        record: dict[str, Any] = {
            "service": args.service,
            "wrapper_pid": os.getpid(),
            "child_pid": child.pid if child else None,
            "started_at_utc": started_at,
            "exited_at_utc": exited_at,
            "exit_code": exit_code,
            "reason": reason,
        }
        if error:
            record["error"] = error
        write_json(args.exit_record, record)
        write_json(
            args.heartbeat,
            record | {"state": "stopped", "updated_at_utc": exited_at},
        )
        args.stop_request.unlink(missing_ok=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
