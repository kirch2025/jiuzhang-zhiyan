from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

RoleCode = Literal["system_admin", "quant_researcher", "data_admin", "auditor"]
UserStatus = Literal["active", "disabled"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class AuthUserState(BaseModel):
    id: UUID
    username: str
    display_name: str
    role_code: RoleCode
    role_name: str
    permissions: list[str]
    must_change_password: bool


class AuthSessionState(BaseModel):
    user: AuthUserState
    csrf_token: str
    expires_at: datetime


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=80)
    role_code: RoleCode
    temporary_password: str = Field(min_length=12, max_length=256)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        return value.strip().lower()


class UserUpdateRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    role_code: RoleCode
    status: UserStatus


class PasswordResetRequest(BaseModel):
    temporary_password: str = Field(min_length=12, max_length=256)


class UserAdminItem(BaseModel):
    id: UUID
    username: str
    display_name: str
    role_code: RoleCode
    role_name: str
    status: UserStatus
    must_change_password: bool
    failed_login_attempts: int
    locked_until: datetime | None
    last_login_at: datetime | None
    created_at: datetime


class UserListResponse(BaseModel):
    items: list[UserAdminItem]


class SessionItem(BaseModel):
    id: UUID
    username: str
    display_name: str
    client_host: str | None
    user_agent: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool = False


class SessionListResponse(BaseModel):
    items: list[SessionItem]


class AuditEventItem(BaseModel):
    id: int
    occurred_at: datetime
    username: str | None
    action: str
    outcome: Literal["succeeded", "failed", "denied"]
    client_host: str | None
    detail: dict[str, object]


class AuditEventListResponse(BaseModel):
    items: list[AuditEventItem]


class MessageResponse(BaseModel):
    message: str
