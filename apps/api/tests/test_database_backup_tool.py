from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_database_backup_uses_custom_archive_without_password_argument() -> None:
    source = (ROOT / "tools" / "database_backup.py").read_text("utf-8")

    assert 'environment["PGPASSWORD"]' in source
    assert '"--format=custom"' in source
    assert '"--no-owner"' in source
    assert '"--no-privileges"' in source
    assert '"--list"' in source
    assert '"one_full_logical_backup_not_pitr"' in source
    assert 'str(config["password"]),' not in source
