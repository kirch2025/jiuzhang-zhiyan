from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.config_store import StoredEnvelope
from app.key_provider import _protect_windows, _unprotect_windows

CONFIG_NAMES = (
    "bootstrap-config.json",
    "data-sources.json",
    "ai-model.json",
)
MASTER_KEY_NAME = "master-key.dpapi"


def _atomic_write(path: Path, content: bytes) -> None:
    temp_path = path.with_suffix(f"{path.suffix}.migrate.tmp")
    temp_path.write_bytes(content)
    os.replace(temp_path, path)


def migrate(config_dir: Path, backup_root: Path) -> Path:
    if os.name != "nt":
        raise RuntimeError("DPAPI migration is only supported on Windows")

    config_dir = config_dir.resolve()
    master_path = config_dir / MASTER_KEY_NAME
    if not master_path.exists():
        raise RuntimeError("Legacy DPAPI master key does not exist")

    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    backup_dir = (backup_root / timestamp).resolve()
    backup_dir.mkdir(parents=True, exist_ok=False)

    source_paths = [master_path]
    source_paths.extend(
        path for name in CONFIG_NAMES if (path := config_dir / name).exists()
    )
    for source in source_paths:
        shutil.copy2(source, backup_dir / source.name)

    old_key = _unprotect_windows(master_path.read_bytes())
    old_cipher = Fernet(old_key)
    plaintext_by_path: dict[Path, tuple[StoredEnvelope, bytes]] = {}
    for name in CONFIG_NAMES:
        path = config_dir / name
        if not path.exists():
            continue
        envelope = StoredEnvelope.model_validate_json(path.read_text("utf-8"))
        plaintext = old_cipher.decrypt(envelope.ciphertext.encode("ascii"))
        json.loads(plaintext)
        plaintext_by_path[path] = (envelope, plaintext)

    new_key = Fernet.generate_key()
    new_cipher = Fernet(new_key)
    migrated_content: dict[Path, bytes] = {}
    for path, (envelope, plaintext) in plaintext_by_path.items():
        migrated = StoredEnvelope(
            version=2,
            ciphertext=new_cipher.encrypt(plaintext).decode("ascii"),
            updated_at=envelope.updated_at,
        )
        migrated_content[path] = migrated.model_dump_json(indent=2).encode("utf-8")
    protected_key = _protect_windows(new_key, machine_scope=True)

    try:
        for path, content in migrated_content.items():
            _atomic_write(path, content)
        _atomic_write(master_path, protected_key)

        verified_key = _unprotect_windows(master_path.read_bytes())
        verified_cipher = Fernet(verified_key)
        for path in migrated_content:
            envelope = StoredEnvelope.model_validate_json(path.read_text("utf-8"))
            json.loads(
                verified_cipher.decrypt(envelope.ciphertext.encode("ascii"))
            )
    except Exception:
        for source in source_paths:
            shutil.copy2(backup_dir / source.name, source)
        raise

    return backup_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migrate Jiuzhang encrypted settings to machine-scope DPAPI."
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=ROOT / "var" / "config",
    )
    parser.add_argument(
        "--backup-root",
        type=Path,
        default=ROOT / "var" / "config-backups",
    )
    args = parser.parse_args()
    backup_dir = migrate(args.config_dir, args.backup_root)
    print(f"DPAPI migration completed; encrypted backup: {backup_dir}")


if __name__ == "__main__":
    main()
