from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
MANAGER = ROOT / "tools" / "service_manager.py"
HEALTH_URL = "http://localhost:3000/"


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


def web_healthy() -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(HEALTH_URL, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Bounded health monitor for the Jiuzhang Web service"
    )
    result.add_argument("--heartbeat", required=True, type=Path)
    result.add_argument("--check-interval-seconds", type=int, default=5)
    result.add_argument("--failure-threshold", type=int, default=3)
    result.add_argument("--max-restarts", type=int, default=2)
    result.add_argument("--restart-window-seconds", type=int, default=600)
    result.add_argument("--max-checks", type=int, default=120960)
    return result


def main() -> int:
    args = parser().parse_args()
    if not 2 <= args.check_interval_seconds <= 60:
        raise SystemExit("check interval must be between 2 and 60 seconds")
    if not 2 <= args.failure_threshold <= 12:
        raise SystemExit("failure threshold must be between 2 and 12")
    if not 1 <= args.max_restarts <= 3:
        raise SystemExit("max restarts must be between 1 and 3")
    if not 60 <= args.restart_window_seconds <= 3600:
        raise SystemExit("restart window must be between 60 and 3600 seconds")
    if not 1 <= args.max_checks <= 120960:
        raise SystemExit("max checks must be between 1 and 120960")

    started_at = utc_now()
    consecutive_failures = 0
    restart_times: list[float] = []
    last_healthy_at: str | None = None
    last_restart_at: str | None = None
    last_restart_error: str | None = None

    for check_count in range(1, args.max_checks + 1):
        restart_times = [
            item
            for item in restart_times
            if time.monotonic() - item <= args.restart_window_seconds
        ]
        restarts_used = len(restart_times)
        healthy = web_healthy()
        now = utc_now()
        if healthy:
            consecutive_failures = 0
            last_healthy_at = now
            state = "monitoring"
        else:
            consecutive_failures += 1
            state = "suspect"

        payload: dict[str, Any] = {
            "service": "web-watchdog",
            "state": state,
            "pid": os.getpid(),
            "started_at_utc": started_at,
            "updated_at_utc": now,
            "check_count": check_count,
            "max_checks": args.max_checks,
            "consecutive_failures": consecutive_failures,
            "failure_threshold": args.failure_threshold,
            "restarts_used": restarts_used,
            "max_restarts": args.max_restarts,
            "restart_window_seconds": args.restart_window_seconds,
            "last_healthy_at_utc": last_healthy_at,
            "last_restart_at_utc": last_restart_at,
            "last_restart_error": last_restart_error,
        }
        write_json(args.heartbeat, payload)

        if consecutive_failures >= args.failure_threshold:
            if restarts_used >= args.max_restarts:
                write_json(
                    args.heartbeat,
                    payload
                    | {
                        "state": "blocked",
                        "updated_at_utc": utc_now(),
                        "reason": "bounded_restart_limit_reached",
                    },
                )
                return 2

            restart_times.append(time.monotonic())
            restarts_used = len(restart_times)
            last_restart_at = utc_now()
            try:
                result = subprocess.run(
                    [
                        str(PYTHON),
                        str(MANAGER),
                        "--action",
                        "start",
                        "--service",
                        "web-only",
                        "--health-timeout-seconds",
                        "30",
                        "--start-reason",
                        "auto_health_recovery",
                    ],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=45,
                    check=False,
                )
                last_restart_error = (
                    None
                    if result.returncode == 0
                    else (result.stderr or result.stdout).strip()[-1000:]
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                last_restart_error = f"{type(exc).__name__}: {exc}"
            consecutive_failures = 0

        time.sleep(args.check_interval_seconds)

    write_json(
        args.heartbeat,
        {
            "service": "web-watchdog",
            "state": "expired",
            "pid": os.getpid(),
            "started_at_utc": started_at,
            "updated_at_utc": utc_now(),
            "check_count": args.max_checks,
            "max_checks": args.max_checks,
            "restarts_used": restarts_used,
            "max_restarts": args.max_restarts,
            "restart_window_seconds": args.restart_window_seconds,
            "last_healthy_at_utc": last_healthy_at,
            "reason": "bounded_monitor_lifetime_reached",
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
