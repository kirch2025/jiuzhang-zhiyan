from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from psycopg.types.json import Jsonb

from .auth_schemas import (
    AuditEventItem,
    AuthSessionState,
    AuthUserState,
    RoleCode,
    SessionItem,
    UserAdminItem,
    UserCreateRequest,
    UserUpdateRequest,
)
from .config_store import EncryptedBootstrapStore
from .database import open_database

SESSION_COOKIE = "jiuzhang_session"
CSRF_HEADER = "x-jiuzhang-csrf-token"
SESSION_LIFETIME = timedelta(hours=8)
LOCK_THRESHOLD = 5
LOCK_DURATION = timedelta(minutes=15)

password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
dummy_password_hash = password_hasher.hash(secrets.token_urlsafe(32))


class AuthenticationError(RuntimeError):
    """Raised when credentials or a session are invalid."""


class AuthorizationError(RuntimeError):
    """Raised when an authenticated user lacks permission."""


class PasswordPolicyError(ValueError):
    """Raised when a password does not satisfy the platform policy."""


class UserConflictError(RuntimeError):
    """Raised when a user mutation would violate identity invariants."""


@dataclass(frozen=True)
class AuthPrincipal:
    id: UUID
    username: str
    display_name: str
    role_code: RoleCode
    role_name: str
    permissions: frozenset[str]
    must_change_password: bool
    session_id: UUID
    expires_at: datetime

    def permits(self, permission: str) -> bool:
        return "*" in self.permissions or permission in self.permissions

    def as_user_state(self) -> AuthUserState:
        return AuthUserState(
            id=self.id,
            username=self.username,
            display_name=self.display_name,
            role_code=self.role_code,
            role_name=self.role_name,
            permissions=sorted(self.permissions),
            must_change_password=self.must_change_password,
        )


def token_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def validate_password_policy(password: str, username: str) -> None:
    failures: list[str] = []
    if len(password) < 12:
        failures.append("至少12个字符")
    if not re.search(r"[a-z]", password):
        failures.append("至少一个小写字母")
    if not re.search(r"[A-Z]", password):
        failures.append("至少一个大写字母")
    if not re.search(r"\d", password):
        failures.append("至少一个数字")
    if not re.search(r"[^A-Za-z0-9]", password):
        failures.append("至少一个特殊字符")
    if username.lower() in password.lower():
        failures.append("不得包含用户名")
    if failures:
        raise PasswordPolicyError("密码必须满足：" + "、".join(failures))


class AuthService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def bootstrap_admin(self, username: str, password: str) -> UserAdminItem:
        normalized = username.strip().lower()
        validate_password_policy(password, normalized)
        with open_database(self.store) as connection:
            existing = connection.execute(
                "select count(*)::integer as count from app_user"
            ).fetchone()
            if existing and int(existing["count"]) > 0:
                raise UserConflictError("系统已存在用户，初始化入口已关闭")
            row = self._insert_user(
                connection,
                username=normalized,
                display_name="系统管理员",
                role_code="system_admin",
                password=password,
            )
            self._audit(
                connection,
                actor_user_id=row["id"],
                username=normalized,
                action="admin.bootstrap",
                outcome="succeeded",
                detail={"role_code": "system_admin"},
            )
            return self._user_item(row)

    def login(
        self,
        username: str,
        password: str,
        *,
        client_host: str | None,
        user_agent: str | None,
    ) -> tuple[AuthSessionState, str]:
        normalized = username.strip().lower()
        now = datetime.now(UTC)
        with open_database(self.store) as connection:
            row = connection.execute(
                """
                select u.*, r.name as role_name, r.permissions
                from app_user u
                join app_role r on r.code=u.role_code
                where lower(u.username)=lower(%s)
                """,
                (normalized,),
            ).fetchone()
            stored_hash = str(row["password_hash"]) if row else dummy_password_hash
            verified = False
            try:
                verified = password_hasher.verify(stored_hash, password)
            except (VerifyMismatchError, InvalidHashError):
                verified = False

            locked = bool(row and row["locked_until"] and row["locked_until"] > now)
            active = bool(row and row["status"] == "active")
            if not row or not verified or locked or not active:
                if row and active and not locked:
                    attempts = int(row["failed_login_attempts"]) + 1
                    locked_until = now + LOCK_DURATION if attempts >= LOCK_THRESHOLD else None
                    connection.execute(
                        """
                        update app_user
                        set failed_login_attempts=%s, locked_until=%s, updated_at=clock_timestamp()
                        where id=%s
                        """,
                        (attempts, locked_until, row["id"]),
                    )
                self._audit(
                    connection,
                    actor_user_id=row["id"] if row else None,
                    username=normalized or None,
                    action="auth.login",
                    outcome="failed",
                    client_host=client_host,
                    user_agent=user_agent,
                    detail={"reason": "invalid_credentials_or_locked"},
                )
                raise AuthenticationError("用户名或密码错误，或账号暂时不可用")

            if password_hasher.check_needs_rehash(stored_hash):
                connection.execute(
                    "update app_user set password_hash=%s where id=%s",
                    (password_hasher.hash(password), row["id"]),
                )
            connection.execute(
                """
                update app_user
                set failed_login_attempts=0, locked_until=null,
                    last_login_at=clock_timestamp(), updated_at=clock_timestamp()
                where id=%s
                """,
                (row["id"],),
            )
            raw_token = secrets.token_urlsafe(48)
            csrf_token = secrets.token_urlsafe(32)
            session_id = uuid4()
            expires_at = now + SESSION_LIFETIME
            connection.execute(
                """
                insert into app_session(
                    id, user_id, token_hash, csrf_token_hash, client_host,
                    user_agent, expires_at
                ) values (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    session_id,
                    row["id"],
                    token_digest(raw_token),
                    token_digest(csrf_token),
                    client_host,
                    (user_agent or "")[:500] or None,
                    expires_at,
                ),
            )
            self._audit(
                connection,
                actor_user_id=row["id"],
                username=str(row["username"]),
                action="auth.login",
                outcome="succeeded",
                client_host=client_host,
                user_agent=user_agent,
                detail={"session_id": str(session_id)},
            )
            principal = self._principal(row, session_id=session_id, expires_at=expires_at)
            return (
                AuthSessionState(
                    user=principal.as_user_state(),
                    csrf_token=csrf_token,
                    expires_at=expires_at,
                ),
                raw_token,
            )

    def authenticate_session(self, raw_token: str) -> AuthPrincipal:
        now = datetime.now(UTC)
        with open_database(self.store) as connection:
            row = connection.execute(
                """
                select u.*, r.name as role_name, r.permissions,
                       s.id as session_id, s.expires_at
                from app_session s
                join app_user u on u.id=s.user_id
                join app_role r on r.code=u.role_code
                where s.token_hash=%s
                  and s.revoked_at is null
                  and s.expires_at>%s
                  and u.status='active'
                """,
                (token_digest(raw_token), now),
            ).fetchone()
            if not row:
                raise AuthenticationError("登录会话无效或已过期")
            connection.execute(
                "update app_session set last_seen_at=clock_timestamp() where id=%s",
                (row["session_id"],),
            )
            return self._principal(
                row,
                session_id=row["session_id"],
                expires_at=row["expires_at"],
            )

    def csrf_valid(self, session_id: UUID, supplied_token: str | None) -> bool:
        if not supplied_token:
            return False
        with open_database(self.store) as connection:
            row = connection.execute(
                "select csrf_token_hash from app_session where id=%s and revoked_at is null",
                (session_id,),
            ).fetchone()
        return bool(
            row
            and hmac.compare_digest(
                str(row["csrf_token_hash"]),
                token_digest(supplied_token),
            )
        )

    def session_state(self, principal: AuthPrincipal, csrf_token: str) -> AuthSessionState:
        return AuthSessionState(
            user=principal.as_user_state(),
            csrf_token=csrf_token,
            expires_at=principal.expires_at,
        )

    def logout(
        self,
        principal: AuthPrincipal,
        client_host: str | None,
        user_agent: str | None,
    ) -> None:
        with open_database(self.store) as connection:
            connection.execute(
                "update app_session set revoked_at=clock_timestamp() where id=%s",
                (principal.session_id,),
            )
            self._audit(
                connection,
                actor_user_id=principal.id,
                username=principal.username,
                action="auth.logout",
                outcome="succeeded",
                client_host=client_host,
                user_agent=user_agent,
            )

    def change_password(
        self,
        principal: AuthPrincipal,
        current_password: str,
        new_password: str,
        *,
        client_host: str | None,
        user_agent: str | None,
    ) -> None:
        validate_password_policy(new_password, principal.username)
        with open_database(self.store) as connection:
            row = connection.execute(
                "select password_hash from app_user where id=%s",
                (principal.id,),
            ).fetchone()
            try:
                valid = bool(
                    row
                    and password_hasher.verify(
                        str(row["password_hash"]),
                        current_password,
                    )
                )
            except (VerifyMismatchError, InvalidHashError):
                valid = False
            if not valid:
                self._audit(
                    connection,
                    actor_user_id=principal.id,
                    username=principal.username,
                    action="auth.password_change",
                    outcome="failed",
                    client_host=client_host,
                    user_agent=user_agent,
                )
                raise AuthenticationError("当前密码不正确")
            connection.execute(
                """
                update app_user
                set password_hash=%s, must_change_password=false,
                    password_changed_at=clock_timestamp(), updated_at=clock_timestamp()
                where id=%s
                """,
                (password_hasher.hash(new_password), principal.id),
            )
            connection.execute(
                """
                update app_session set revoked_at=clock_timestamp()
                where user_id=%s and id<>%s and revoked_at is null
                """,
                (principal.id, principal.session_id),
            )
            self._audit(
                connection,
                actor_user_id=principal.id,
                username=principal.username,
                action="auth.password_change",
                outcome="succeeded",
                client_host=client_host,
                user_agent=user_agent,
            )

    def list_users(self) -> list[UserAdminItem]:
        with open_database(self.store) as connection:
            rows = connection.execute(
                """
                select u.*, r.name as role_name
                from app_user u join app_role r on r.code=u.role_code
                order by u.created_at, lower(u.username)
                """
            ).fetchall()
        return [self._user_item(row) for row in rows]

    def create_user(self, actor: AuthPrincipal, request: UserCreateRequest) -> UserAdminItem:
        validate_password_policy(request.temporary_password, request.username)
        try:
            with open_database(self.store) as connection:
                row = self._insert_user(
                    connection,
                    username=request.username,
                    display_name=request.display_name,
                    role_code=request.role_code,
                    password=request.temporary_password,
                )
                self._audit(
                    connection,
                    actor_user_id=actor.id,
                    username=actor.username,
                    action="user.create",
                    outcome="succeeded",
                    detail={"target_username": request.username, "role_code": request.role_code},
                )
                return self._user_item(row)
        except psycopg.errors.UniqueViolation as exc:
            raise UserConflictError("用户名已存在") from exc

    def update_user(
        self,
        actor: AuthPrincipal,
        user_id: UUID,
        request: UserUpdateRequest,
    ) -> UserAdminItem:
        with open_database(self.store) as connection:
            target = connection.execute("select * from app_user where id=%s", (user_id,)).fetchone()
            if not target:
                raise AuthenticationError("用户不存在")
            removing_admin = target["role_code"] == "system_admin" and (
                request.role_code != "system_admin" or request.status != "active"
            )
            if removing_admin:
                count = connection.execute(
                    """
                    select count(*)::integer as count from app_user
                    where role_code='system_admin' and status='active'
                    """
                ).fetchone()
                if count and int(count["count"]) <= 1:
                    raise UserConflictError("必须保留至少一个启用的系统管理员")
            row = connection.execute(
                """
                update app_user
                set display_name=%s, role_code=%s, status=%s,
                    failed_login_attempts=case
                        when %s='active' then 0 else failed_login_attempts end,
                    locked_until=case when %s='active' then null else locked_until end,
                    updated_at=clock_timestamp()
                where id=%s
                returning *
                """,
                (
                    request.display_name,
                    request.role_code,
                    request.status,
                    request.status,
                    request.status,
                    user_id,
                ),
            ).fetchone()
            role = connection.execute(
                "select name from app_role where code=%s",
                (request.role_code,),
            ).fetchone()
            assert row is not None and role is not None
            row["role_name"] = role["name"]
            if request.status == "disabled":
                connection.execute(
                    """
                    update app_session set revoked_at=clock_timestamp()
                    where user_id=%s and revoked_at is null
                    """,
                    (user_id,),
                )
            self._audit(
                connection,
                actor_user_id=actor.id,
                username=actor.username,
                action="user.update",
                outcome="succeeded",
                detail={
                    "target_username": str(target["username"]),
                    "role_code": request.role_code,
                    "status": request.status,
                },
            )
            return self._user_item(row)

    def reset_password(self, actor: AuthPrincipal, user_id: UUID, password: str) -> None:
        with open_database(self.store) as connection:
            target = connection.execute(
                "select username from app_user where id=%s",
                (user_id,),
            ).fetchone()
            if not target:
                raise AuthenticationError("用户不存在")
            validate_password_policy(password, str(target["username"]))
            connection.execute(
                """
                update app_user
                set password_hash=%s, must_change_password=true,
                    failed_login_attempts=0, locked_until=null, updated_at=clock_timestamp()
                where id=%s
                """,
                (password_hasher.hash(password), user_id),
            )
            connection.execute(
                """
                update app_session set revoked_at=clock_timestamp()
                where user_id=%s and revoked_at is null
                """,
                (user_id,),
            )
            self._audit(
                connection,
                actor_user_id=actor.id,
                username=actor.username,
                action="user.password_reset",
                outcome="succeeded",
                detail={"target_username": str(target["username"])},
            )

    def list_sessions(self, current_session_id: UUID) -> list[SessionItem]:
        with open_database(self.store) as connection:
            rows = connection.execute(
                """
                select s.*, u.username, u.display_name
                from app_session s join app_user u on u.id=s.user_id
                where s.revoked_at is null and s.expires_at>clock_timestamp()
                order by s.last_seen_at desc
                """
            ).fetchall()
        return [
            SessionItem(
                **row,
                current=row["id"] == current_session_id,
            )
            for row in rows
        ]

    def revoke_session(self, actor: AuthPrincipal, session_id: UUID) -> None:
        with open_database(self.store) as connection:
            connection.execute(
                """
                update app_session set revoked_at=clock_timestamp()
                where id=%s and revoked_at is null
                """,
                (session_id,),
            )
            self._audit(
                connection,
                actor_user_id=actor.id,
                username=actor.username,
                action="session.revoke",
                outcome="succeeded",
                detail={"session_id": str(session_id)},
            )

    def list_audit_events(self, limit: int = 100) -> list[AuditEventItem]:
        with open_database(self.store) as connection:
            rows = connection.execute(
                """
                select id, occurred_at, username, action, outcome, client_host, detail
                from auth_audit_event
                order by occurred_at desc
                limit %s
                """,
                (limit,),
            ).fetchall()
        return [AuditEventItem.model_validate(row) for row in rows]

    @staticmethod
    def _insert_user(
        connection: psycopg.Connection[dict[str, Any]],
        *,
        username: str,
        display_name: str,
        role_code: RoleCode,
        password: str,
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            insert into app_user(
                id, username, display_name, password_hash, role_code,
                status, must_change_password
            ) values (%s, %s, %s, %s, %s, 'active', true)
            returning *
            """,
            (uuid4(), username, display_name, password_hasher.hash(password), role_code),
        ).fetchone()
        assert row is not None
        role = connection.execute(
            "select name from app_role where code=%s",
            (role_code,),
        ).fetchone()
        assert role is not None
        row["role_name"] = role["name"]
        return row

    @staticmethod
    def _principal(
        row: dict[str, Any],
        *,
        session_id: UUID,
        expires_at: datetime,
    ) -> AuthPrincipal:
        permissions = row["permissions"] if isinstance(row["permissions"], list) else []
        return AuthPrincipal(
            id=row["id"],
            username=str(row["username"]),
            display_name=str(row["display_name"]),
            role_code=row["role_code"],
            role_name=str(row["role_name"]),
            permissions=frozenset(str(item) for item in permissions),
            must_change_password=bool(row["must_change_password"]),
            session_id=session_id,
            expires_at=expires_at,
        )

    @staticmethod
    def _user_item(row: dict[str, Any]) -> UserAdminItem:
        return UserAdminItem.model_validate(row)

    @staticmethod
    def _audit(
        connection: psycopg.Connection[dict[str, Any]],
        *,
        actor_user_id: UUID | None,
        username: str | None,
        action: str,
        outcome: str,
        client_host: str | None = None,
        user_agent: str | None = None,
        detail: dict[str, object] | None = None,
    ) -> None:
        connection.execute(
            """
            insert into auth_audit_event(
                actor_user_id, username, action, outcome,
                client_host, user_agent, detail
            ) values (%s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                actor_user_id,
                username,
                action,
                outcome,
                client_host,
                (user_agent or "")[:500] or None,
                Jsonb(detail or {}),
            ),
        )
