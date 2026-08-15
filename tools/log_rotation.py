from __future__ import annotations

from pathlib import Path


def rotate_log_before_start(
    path: Path,
    *,
    max_bytes: int = 20 * 1024 * 1024,
    backup_count: int = 5,
) -> bool:
    """Rotate a closed managed-service log before reopening it for append."""

    if max_bytes < 1 or backup_count < 1:
        raise ValueError("log rotation bounds must be positive")
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    if size < max_bytes:
        return False
    oldest = path.with_name(f"{path.name}.{backup_count}")
    oldest.unlink(missing_ok=True)
    for index in range(backup_count - 1, 0, -1):
        source = path.with_name(f"{path.name}.{index}")
        if source.exists():
            source.replace(path.with_name(f"{path.name}.{index + 1}"))
    path.replace(path.with_name(f"{path.name}.1"))
    return True
