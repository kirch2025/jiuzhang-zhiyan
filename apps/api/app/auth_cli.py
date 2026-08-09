from __future__ import annotations

import argparse
import getpass

from .auth_service import AuthService, PasswordPolicyError, UserConflictError
from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .database import DatabaseUnavailableError, open_database
from .migrations import MigrationError, apply_migrations


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="九章智研本机用户初始化工具")
    result.add_argument("command", choices=("bootstrap-admin", "admin-status"))
    result.add_argument("--username", default="admin")
    return result


def main() -> int:
    args = parser().parse_args()
    if args.command == "admin-status":
        try:
            with open_database(EncryptedBootstrapStore()) as connection:
                row = connection.execute(
                    """
                    select username, password_hash, must_change_password,
                           role_code, status
                    from app_user where lower(username)=lower(%s)
                    """,
                    (args.username,),
                ).fetchone()
        except (ConfigStoreError, DatabaseUnavailableError) as exc:
            print(f"admin_status=error detail={exc}")
            return 1
        if not row:
            print("admin_status=missing")
            return 1
        hashed = str(row["password_hash"]).startswith("$argon2id$")
        print(
            "admin_status=ready "
            f"username={row['username']} role={row['role_code']} status={row['status']} "
            f"password_hash={'argon2id' if hashed else 'invalid'} "
            f"must_change_password={str(bool(row['must_change_password'])).lower()}"
        )
        return 0

    password = getpass.getpass("请输入系统管理员初始密码：")
    confirmation = getpass.getpass("请再次输入初始密码：")
    if password != confirmation:
        print("两次输入的密码不一致")
        return 1
    try:
        store = EncryptedBootstrapStore()
        with open_database(store) as connection:
            applied = apply_migrations(connection)
        user = AuthService(store).bootstrap_admin(args.username, password)
    except (
        DatabaseUnavailableError,
        ConfigStoreError,
        MigrationError,
        PasswordPolicyError,
        UserConflictError,
    ) as exc:
        print(f"管理员初始化失败：{exc}")
        return 1
    migration_message = f"，应用迁移{len(applied)}项" if applied else ""
    print(f"系统管理员已创建：{user.username}{migration_message}；首次登录必须修改密码")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
