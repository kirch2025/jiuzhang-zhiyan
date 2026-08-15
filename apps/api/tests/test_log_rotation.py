import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

from log_rotation import rotate_log_before_start  # noqa: E402


def test_log_rotation_preserves_bounded_backups(tmp_path: Path) -> None:
    log = tmp_path / "api.stderr.log"
    log.write_bytes(b"current")
    (tmp_path / "api.stderr.log.1").write_bytes(b"previous")
    (tmp_path / "api.stderr.log.2").write_bytes(b"oldest")

    assert rotate_log_before_start(log, max_bytes=1, backup_count=2) is True

    assert not log.exists()
    assert (tmp_path / "api.stderr.log.1").read_bytes() == b"current"
    assert (tmp_path / "api.stderr.log.2").read_bytes() == b"previous"


def test_log_rotation_skips_small_or_missing_logs(tmp_path: Path) -> None:
    log = tmp_path / "worker.stdout.log"
    assert rotate_log_before_start(log, max_bytes=10, backup_count=2) is False
    log.write_bytes(b"small")
    assert rotate_log_before_start(log, max_bytes=10, backup_count=2) is False


def test_log_rotation_rejects_unbounded_configuration(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="positive"):
        rotate_log_before_start(tmp_path / "log", max_bytes=0)
