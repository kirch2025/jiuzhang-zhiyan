from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
API_ROOT = ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.config_store import EncryptedBootstrapStore  # noqa: E402

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _binary(name: str) -> Path:
    resolved = shutil.which(name)
    candidates = [
        Path(resolved) if resolved else None,
        Path("C:/Program Files/PostgreSQL/18/bin") / f"{name}.exe",
        Path("C:/Program Files/PostgreSQL/18/pgAdmin 4/runtime") / f"{name}.exe",
    ]
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return candidate
    raise RuntimeError(f"PostgreSQL工具{name}不可用")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    config = EncryptedBootstrapStore().raw_database()
    if config is None:
        raise RuntimeError("PostgreSQL尚未配置")
    pg_dump = _binary("pg_dump")
    pg_restore = _binary("pg_restore")
    target_dir = ROOT / "var" / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(SHANGHAI)
    stem = f"jiuzhang-{now:%Y%m%d-%H%M%S}"
    archive = target_dir / f"{stem}.dump"
    partial = target_dir / f"{stem}.dump.partial"
    manifest = target_dir / f"{stem}.manifest.json"
    environment = os.environ.copy()
    environment["PGPASSWORD"] = str(config["password"])
    environment["PGSSLMODE"] = str(config["sslmode"])
    args = [
        str(pg_dump),
        "--host",
        str(config["host"]),
        "--port",
        str(config["port"]),
        "--username",
        str(config["username"]),
        "--dbname",
        str(config["database"]),
        "--format=custom",
        "--compress=6",
        "--no-owner",
        "--no-privileges",
        "--file",
        str(partial),
    ]
    try:
        subprocess.run(args, env=environment, check=True, timeout=1800)
        os.replace(partial, archive)
        subprocess.run(
            [str(pg_restore), "--list", str(archive)],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=300,
        )
    finally:
        environment.pop("PGPASSWORD", None)
        if partial.exists():
            partial.unlink()
    result = {
        "status": "ok",
        "created_at": now.isoformat(),
        "archive": str(archive),
        "format": "postgresql_custom",
        "database": str(config["database"]),
        "size_bytes": archive.stat().st_size,
        "sha256": _sha256(archive),
        "validation": "pg_restore_list_passed",
        "scope": "one_full_logical_backup_not_pitr",
    }
    manifest.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({**result, "manifest": str(manifest)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
