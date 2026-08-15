from __future__ import annotations

import argparse
import ctypes
import json
import os
import socket
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from log_rotation import rotate_log_before_start

if os.name != "nt":
    raise SystemExit("service_manager.py currently supports Windows only")

CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_uint32),
        ("dwHighDateTime", ctypes.c_uint32),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


kernel32.OpenProcess.argtypes = [
    ctypes.c_uint32,
    ctypes.c_bool,
    ctypes.c_uint32,
]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = ctypes.c_bool
kernel32.GetProcessTimes.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
]
kernel32.GetProcessTimes.restype = ctypes.c_bool
kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
kernel32.TerminateProcess.restype = ctypes.c_bool
kernel32.CreateToolhelp32Snapshot.argtypes = [
    ctypes.c_uint32,
    ctypes.c_uint32,
]
kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
kernel32.Process32FirstW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(PROCESSENTRY32W),
]
kernel32.Process32FirstW.restype = ctypes.c_bool
kernel32.Process32NextW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(PROCESSENTRY32W),
]
kernel32.Process32NextW.restype = ctypes.c_bool


@dataclass(frozen=True)
class ServiceDefinition:
    name: str
    port: int | None
    cwd: Path
    command: list[str]
    health_url: str
    health_kind: str


ROOT = Path(__file__).resolve().parents[1]
RUN_ROOT = ROOT / "var" / "run"
LOG_ROOT = ROOT / "var" / "logs"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
NODE = Path(r"C:\Program Files\nodejs\node.exe")
VINEXT = ROOT / "apps" / "web" / "node_modules" / "vinext" / "dist" / "cli.js"
PROCESS_WRAPPER = ROOT / "tools" / "managed_process_wrapper.py"
WEB_WATCHDOG = ROOT / "tools" / "web_watchdog.py"
WEB_PROCESS_HEARTBEAT = RUN_ROOT / "web-process.heartbeat.json"
WEB_EXIT_RECORD = RUN_ROOT / "web.last-exit.json"
WEB_STOP_REQUEST = RUN_ROOT / "web.stop-request.json"
DEFAULT_LOOPBACK_PROXY = "http://127.0.0.1:10090"


def available_loopback_proxy() -> str | None:
    """Return the operator-configured or locally reachable outbound proxy.

    Detached API and Worker processes may not see the interactive user's
    WinINET registry view.  Preserve an explicit environment override first;
    otherwise use the known loopback proxy only when its TCP listener is live.
    No credential, TLS, or supplier response validation is bypassed here.
    """
    explicit = os.getenv("JIUZHANG_OUTBOUND_PROXY", "").strip()
    if explicit:
        return explicit
    try:
        with socket.create_connection(("127.0.0.1", 10090), timeout=0.25):
            return DEFAULT_LOOPBACK_PROXY
    except OSError:
        return None


def data_service_environment(tushare_endpoint: str | None) -> dict[str, str]:
    environment: dict[str, str] = {}
    if tushare_endpoint:
        environment["JIUZHANG_TUSHARE_ENDPOINT"] = tushare_endpoint
    outbound_proxy = available_loopback_proxy()
    if outbound_proxy:
        environment["JIUZHANG_OUTBOUND_PROXY"] = outbound_proxy
    return environment


def definitions() -> dict[str, ServiceDefinition]:
    return {
        "api": ServiceDefinition(
            name="api",
            port=8000,
            cwd=ROOT / "apps" / "api",
            command=[
                str(PYTHON),
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "localhost",
                "--port",
                "8000",
            ],
            health_url="http://127.0.0.1:8000/ready",
            health_kind="api",
        ),
        "worker": ServiceDefinition(
            name="worker",
            port=None,
            cwd=ROOT / "apps" / "api",
            command=[str(PYTHON), "-m", "app.sync_worker"],
            health_url=str(RUN_ROOT / "sync-worker.heartbeat.json"),
            health_kind="heartbeat",
        ),
        "web": ServiceDefinition(
            name="web",
            port=3000,
            cwd=ROOT / "apps" / "web",
            command=[
                str(PYTHON),
                str(PROCESS_WRAPPER),
                "--service",
                "web",
                "--heartbeat",
                str(WEB_PROCESS_HEARTBEAT),
                "--exit-record",
                str(WEB_EXIT_RECORD),
                "--stop-request",
                str(WEB_STOP_REQUEST),
                "--",
                str(NODE),
                str(VINEXT),
                "dev",
                "--hostname",
                "127.0.0.1",
                "--port",
                "3000",
            ],
            health_url="http://localhost:3000/",
            health_kind="web",
        ),
        "web-watchdog": ServiceDefinition(
            name="web-watchdog",
            port=None,
            cwd=ROOT,
            command=[
                str(PYTHON),
                str(WEB_WATCHDOG),
                "--heartbeat",
                str(RUN_ROOT / "web-watchdog.heartbeat.json"),
                "--check-interval-seconds",
                "5",
                "--failure-threshold",
                "3",
                "--max-restarts",
                "2",
                "--max-checks",
                "120960",
            ],
            health_url=str(RUN_ROOT / "web-watchdog.heartbeat.json"),
            health_kind="heartbeat",
        ),
    }


def process_creation_time(pid: int) -> int | None:
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION,
        False,
        pid,
    )
    if not handle:
        return None
    try:
        creation = FILETIME()
        exit_time = FILETIME()
        kernel_time = FILETIME()
        user_time = FILETIME()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        ):
            return None
        return (creation.dwHighDateTime << 32) | creation.dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)


def process_snapshot() -> dict[int, int]:
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        return {}
    parents: dict[int, int] = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return {}
        while True:
            parents[int(entry.th32ProcessID)] = int(
                entry.th32ParentProcessID
            )
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                break
        return parents
    finally:
        kernel32.CloseHandle(snapshot)


def descendants(root_pid: int) -> list[int]:
    parents = process_snapshot()
    children: dict[int, list[int]] = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    result: list[int] = []

    def visit(parent: int) -> None:
        for child in children.get(parent, []):
            visit(child)
            result.append(child)

    visit(root_pid)
    return result


def terminate_pid(pid: int, creation_time: int | None = None) -> None:
    if creation_time is not None and process_creation_time(pid) != creation_time:
        return
    handle = kernel32.OpenProcess(
        PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION,
        False,
        pid,
    )
    if not handle:
        return
    try:
        kernel32.TerminateProcess(handle, 1)
    finally:
        kernel32.CloseHandle(handle)


def metadata_path(service: ServiceDefinition) -> Path:
    return RUN_ROOT / f"{service.name}.json"


def read_metadata(service: ServiceDefinition) -> dict[str, Any] | None:
    path = metadata_path(service)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None


def write_metadata(
    service: ServiceDefinition,
    metadata: dict[str, Any],
) -> None:
    path = metadata_path(service)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        "utf-8",
    )
    temporary.replace(path)


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None


def request_web_stop(reason: str) -> None:
    temporary = WEB_STOP_REQUEST.with_name(
        f".{WEB_STOP_REQUEST.name}.{os.getpid()}.tmp"
    )
    temporary.write_text(
        json.dumps(
            {"reason": reason, "requested_at_utc": utc_now()},
            ensure_ascii=False,
            indent=2,
        ),
        "utf-8",
    )
    temporary.replace(WEB_STOP_REQUEST)


def remove_metadata(service: ServiceDefinition) -> None:
    metadata_path(service).unlink(missing_ok=True)


def same_managed_root(metadata: dict[str, Any]) -> bool:
    if "pid" not in metadata or "creation_filetime" not in metadata:
        return False
    return process_creation_time(int(metadata["pid"])) == int(
        metadata["creation_filetime"]
    )


def terminate_managed(
    service: ServiceDefinition,
    metadata: dict[str, Any] | None,
) -> None:
    if not metadata:
        remove_metadata(service)
        return
    root_pid = int(metadata["pid"])
    if same_managed_root(metadata):
        for pid in descendants(root_pid):
            terminate_pid(pid)
        if service.name == "web":
            wrapper_deadline = time.monotonic() + 1
            while (
                time.monotonic() < wrapper_deadline
                and process_creation_time(root_pid)
                == int(metadata["creation_filetime"])
            ):
                time.sleep(0.05)
        terminate_pid(root_pid, int(metadata["creation_filetime"]))
    for item in reversed(metadata.get("known_processes", [])):
        terminate_pid(int(item["pid"]), int(item["creation_filetime"]))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        alive = [
            item
            for item in metadata.get("known_processes", [])
            if process_creation_time(int(item["pid"]))
            == int(item["creation_filetime"])
        ]
        if not alive:
            break
        time.sleep(0.1)
    remove_metadata(service)


def port_open(port: int) -> bool:
    for host in ("127.0.0.1", "::1", "localhost"):
        try:
            with socket.create_connection((host, port), timeout=0.3):
                return True
        except OSError:
            continue
    return False


def healthy(service: ServiceDefinition) -> bool:
    if service.health_kind == "heartbeat":
        heartbeat = Path(service.health_url)
        try:
            return time.time() - heartbeat.stat().st_mtime <= 10
        except OSError:
            return False
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(service.health_url, timeout=2) as response:
            if response.status != 200:
                return False
            if service.health_kind == "api":
                payload = json.loads(response.read().decode("utf-8"))
                return payload.get("status") == "ok"
            return True
    except (OSError, ValueError):
        return False


def known_processes(root_pid: int) -> list[dict[str, int]]:
    pids = [root_pid, *reversed(descendants(root_pid))]
    result: list[dict[str, int]] = []
    for pid in pids:
        creation = process_creation_time(pid)
        if creation is not None:
            result.append({"pid": pid, "creation_filetime": creation})
    return result


def start_service(
    service: ServiceDefinition,
    health_timeout_seconds: int,
    environment: dict[str, str] | None = None,
    replacement_reason: str = "unhealthy_replacement",
) -> bool:
    existing = read_metadata(service)
    if existing and same_managed_root(existing) and healthy(service):
        print(f"{service.name}: already healthy (PID {existing['pid']})")
        return False
    if existing:
        if service.name == "web" and same_managed_root(existing):
            request_web_stop(replacement_reason)
        terminate_managed(service, existing)
    if service.port is not None and port_open(service.port):
        raise RuntimeError(
            f"{service.name}: port {service.port} is already occupied"
        )
    if not Path(service.command[0]).exists():
        raise RuntimeError(
            f"{service.name}: executable does not exist: {service.command[0]}"
        )
    if service.health_kind == "heartbeat":
        Path(service.health_url).unlink(missing_ok=True)
    if service.name == "web":
        WEB_STOP_REQUEST.unlink(missing_ok=True)

    stdout_path = LOG_ROOT / f"{service.name}.stdout.log"
    stderr_path = LOG_ROOT / f"{service.name}.stderr.log"
    rotate_log_before_start(stdout_path)
    rotate_log_before_start(stderr_path)
    with (
        stdout_path.open("ab", buffering=0) as stdout,
        stderr_path.open("ab", buffering=0) as stderr,
        open(os.devnull, "rb") as stdin,
    ):
        process = subprocess.Popen(
            service.command,
            cwd=service.cwd,
            env=os.environ | (environment or {}),
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            close_fds=True,
            creationflags=(
                DETACHED_PROCESS
                | CREATE_NEW_PROCESS_GROUP
                | CREATE_NO_WINDOW
                | CREATE_BREAKAWAY_FROM_JOB
            ),
        )
    creation = process_creation_time(process.pid)
    if creation is None:
        raise RuntimeError(f"{service.name}: cannot verify process identity")
    metadata: dict[str, Any] = {
        "service": service.name,
        "pid": process.pid,
        "creation_filetime": creation,
        "port": service.port,
        "health_url": service.health_url,
        "created_at_utc": utc_now(),
        "last_health_at_utc": None,
        "last_health_status": "starting",
        "known_processes": [
            {"pid": process.pid, "creation_filetime": creation}
        ],
    }
    write_metadata(service, metadata)

    deadline = time.monotonic() + health_timeout_seconds
    while time.monotonic() < deadline:
        if process_creation_time(process.pid) != creation:
            remove_metadata(service)
            raise RuntimeError(
                f"{service.name}: exited before health check passed; "
                f"inspect {stderr_path}"
            )
        if healthy(service):
            metadata["known_processes"] = known_processes(process.pid)
            metadata["last_health_at_utc"] = utc_now()
            metadata["last_health_status"] = "healthy"
            write_metadata(service, metadata)
            print(
                f"{service.name}: healthy "
                f"(PID {process.pid}"
                f"{f', port {service.port}' if service.port is not None else ''})"
            )
            return True
        time.sleep(0.5)

    terminate_managed(service, metadata)
    raise RuntimeError(
        f"{service.name}: health check timed out after "
        f"{health_timeout_seconds} seconds; process tree was reclaimed"
    )


def stop_service(service: ServiceDefinition) -> None:
    metadata = read_metadata(service)
    if metadata:
        pid = metadata.get("pid")
        if service.name == "web" and same_managed_root(metadata):
            request_web_stop("manual_stop")
        terminate_managed(service, metadata)
        print(f"{service.name}: stopped managed process tree rooted at PID {pid}")
    else:
        print(f"{service.name}: no managed process")


def status_service(service: ServiceDefinition) -> dict[str, Any]:
    metadata = read_metadata(service)
    root_alive = bool(metadata and same_managed_root(metadata))
    is_healthy = healthy(service) if root_alive else False
    if metadata and root_alive:
        metadata["last_health_at_utc"] = utc_now()
        metadata["last_health_status"] = (
            "healthy" if is_healthy else "unhealthy"
        )
        metadata["known_processes"] = known_processes(int(metadata["pid"]))
        write_metadata(service, metadata)
    return {
        "service": service.name,
        "managed_pid": metadata.get("pid") if root_alive and metadata else None,
        "process_alive": root_alive,
        "port": service.port,
        "port_open": port_open(service.port) if service.port is not None else None,
        "healthy": is_healthy,
        "metadata": str(metadata_path(service)),
        "last_health_at_utc": (
            metadata.get("last_health_at_utc") if metadata else None
        ),
        "last_health_status": (
            metadata.get("last_health_status") if metadata else "stopped"
        ),
        "last_exit": (
            read_json(WEB_EXIT_RECORD) if service.name == "web" else None
        ),
        "process_heartbeat": (
            read_json(WEB_PROCESS_HEARTBEAT)
            if service.name == "web"
            else None
        ),
    }


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Jiuzhang managed development service controller"
    )
    result.add_argument(
        "--action",
        required=True,
        choices=("start", "stop", "status"),
    )
    result.add_argument(
        "--service",
        default="all",
        choices=(
            "all",
            "api",
            "worker",
            "web",
            "web-only",
            "web-watchdog",
        ),
    )
    result.add_argument(
        "--health-timeout-seconds",
        type=int,
        default=30,
    )
    result.add_argument("--tushare-endpoint")
    result.add_argument(
        "--start-reason",
        default="unhealthy_replacement",
        choices=("unhealthy_replacement", "auto_health_recovery"),
    )
    return result


def main() -> int:
    args = parser().parse_args()
    if not 5 <= args.health_timeout_seconds <= 120:
        raise SystemExit("health timeout must be between 5 and 120 seconds")
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    registered = definitions()
    if args.service == "all":
        names = ["api", "worker", "web", "web-watchdog"]
    elif args.service == "web":
        names = ["web", "web-watchdog"]
    elif args.service == "web-only":
        names = ["web"]
    else:
        names = [args.service]

    if args.action == "status":
        print(
            json.dumps(
                [status_service(registered[name]) for name in names],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.action == "stop":
        for name in reversed(names):
            stop_service(registered[name])
        return 0

    started: list[str] = []
    try:
        for name in names:
            environment = (
                data_service_environment(args.tushare_endpoint)
                if name in {"api", "worker"}
                else None
            )
            if environment is not None:
                environment["JIUZHANG_DB_APPLICATION_NAME"] = f"jiuzhang-{name}"
            was_started = start_service(
                registered[name],
                args.health_timeout_seconds,
                environment,
                args.start_reason,
            )
            if was_started:
                started.append(name)
    except Exception:
        for name in reversed(started):
            stop_service(registered[name])
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
