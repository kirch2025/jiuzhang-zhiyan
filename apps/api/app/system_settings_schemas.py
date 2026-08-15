from datetime import date, datetime, time
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field, SecretStr, field_validator, model_validator

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]


class DatabaseConnectionInput(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=5432, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=128)
    password: SecretStr
    database: str = Field(default="jiu", min_length=1, max_length=128)
    sslmode: SslMode = "prefer"

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        clean = value.strip()
        if "://" in clean or any(char.isspace() for char in clean):
            raise ValueError("连接地址应为主机名或IP，不应包含协议或空格")
        return clean

    @field_validator("username", "database")
    @classmethod
    def validate_identifier(cls, value: str) -> str:
        clean = value.strip()
        if not clean or any(char.isspace() for char in clean):
            raise ValueError("用户名和数据库名不能为空或包含空格")
        return clean


class DatabaseConnectionState(BaseModel):
    configured: bool
    host: str | None = None
    port: int | None = None
    username: str | None = None
    database: str | None = None
    sslmode: SslMode | None = None
    password_configured: bool = False
    updated_at: str | None = None


class ConnectionTestResult(BaseModel):
    ok: bool
    message: str
    server_version: str | None = None


class HealthResult(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "jiuzhang-api"
    version: str = "0.1.0"


ReadinessState = Literal["ready", "unconfigured"]


class ReadinessResult(HealthResult):
    checks: dict[str, ReadinessState]


class OperationsMetricsState(BaseModel):
    request_count: int
    server_error_count: int
    average_duration_ms: float
    maximum_duration_ms: float
    database_pool: dict[str, int]
    durable_queue: dict[str, int]
    database_available: bool


class AccessPolicyState(BaseModel):
    mode: Literal["local_trusted", "operator_token"]
    operator_token_configured: bool
    loopback_mutations_allowed: bool
    remote_mutations_allowed: bool
    deployment_mode: Literal["local", "test", "production"]
    authentication_disabled: bool
    secure_cookies: bool
    hsts_enabled: bool
    operator_token_required: bool
    current_mode_valid: bool
    production_ready: bool
    violations: list[str] = Field(default_factory=list)


DataSourceName = Literal["tdx", "tushare", "akshare"]


def default_data_source_priority() -> list[DataSourceName]:
    return ["tdx", "tushare", "akshare"]


class DataSourcesInput(BaseModel):
    tushare_token: SecretStr = Field(min_length=16)
    tdx_access_key: SecretStr = Field(min_length=16)
    akshare_enabled: bool = True
    priority: list[DataSourceName] = Field(
        default_factory=default_data_source_priority,
        min_length=3,
        max_length=3,
    )

    @model_validator(mode="after")
    def validate_priority(self) -> "DataSourcesInput":
        if set(self.priority) != {"tdx", "tushare", "akshare"}:
            raise ValueError("数据源顺序必须完整包含通达信、Tushare和AKShare")
        return self


class DataSourcesState(BaseModel):
    configured: bool
    tushare_token_configured: bool = False
    tdx_access_key_configured: bool = False
    akshare_enabled: bool = True
    priority: list[DataSourceName] = Field(default_factory=default_data_source_priority)
    updated_at: str | None = None


class TdxConnectivityState(BaseModel):
    provider: Literal["tdx"] = "tdx"
    configured: bool
    status: Literal["ok", "error", "unconfigured"]
    message: str
    checked_at: datetime
    latency_ms: int | None = None


AiModelProtocol = Literal["openai_compatible"]


class AiModelInput(BaseModel):
    provider: str = Field(default="mimo", min_length=2, max_length=48, pattern=r"^[a-z0-9_-]+$")
    provider_name: str = Field(default="Xiaomi MiMo", min_length=2, max_length=80)
    protocol: AiModelProtocol = "openai_compatible"
    base_url: AnyHttpUrl
    model: str = Field(min_length=1, max_length=128)
    api_key: SecretStr | None = None

    @field_validator("provider_name")
    @classmethod
    def validate_provider_name(cls, value: str) -> str:
        return value.strip()

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        clean = value.strip()
        if any(char.isspace() for char in clean):
            raise ValueError("模型ID不能包含空格")
        return clean

    @model_validator(mode="after")
    def validate_endpoint_and_key(self) -> "AiModelInput":
        host = (self.base_url.host or "").lower()
        is_loopback = host in {"localhost", "127.0.0.1", "::1"}
        if self.base_url.scheme != "https" and not is_loopback:
            raise ValueError("公网AI端点必须使用HTTPS；仅本机回环端点可使用HTTP")
        if self.api_key is not None and not self.api_key.get_secret_value().strip():
            self.api_key = None
        return self


class AiModelState(BaseModel):
    configured: bool
    provider: str | None = None
    provider_name: str | None = None
    protocol: AiModelProtocol | None = None
    base_url: str | None = None
    model: str | None = None
    api_key_configured: bool = False
    updated_at: str | None = None


class AiModelProviderPreset(BaseModel):
    id: str
    name: str
    base_url: str
    default_model: str
    model_examples: list[str] = Field(default_factory=list, max_length=8)
    protocol: AiModelProtocol = "openai_compatible"
    note: str
    custom_endpoint: bool = False


class AutomationScheduleInput(BaseModel):
    enabled: bool = True
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    midday_enabled: bool = True
    midday_time: str = "11:35"
    primary_time: str = "15:30"
    retry_time: str = "17:30"
    max_attempts: int = Field(default=2, ge=1, le=2)
    advance_research: bool = True

    @field_validator("midday_time", "primary_time", "retry_time")
    @classmethod
    def validate_schedule_time(cls, value: str) -> str:
        clean = value.strip()
        try:
            parsed = datetime.strptime(clean, "%H:%M")
        except ValueError as exc:
            raise ValueError("自动任务时间必须使用HH:MM格式") from exc
        return parsed.strftime("%H:%M")

    @model_validator(mode="after")
    def validate_retry_order(self) -> "AutomationScheduleInput":
        midday = datetime.strptime(self.midday_time, "%H:%M").time()
        primary = datetime.strptime(self.primary_time, "%H:%M").time()
        retry = datetime.strptime(self.retry_time, "%H:%M").time()
        if not time(11, 30) <= midday < time(13, 0):
            raise ValueError("午间快照时间必须位于11:30至13:00之间")
        if retry <= primary:
            raise ValueError("重试时间必须晚于首次执行时间")
        return self


class AutomationScheduleState(AutomationScheduleInput):
    configured: bool = False
    updated_at: str | None = None
    scheduler_running: bool = False
    last_check_at: datetime | None = None
    last_decision: str = "尚未启动自动调度"
    last_job_id: UUID | None = None
    last_target_trade_date: date | None = None
    next_check_at: datetime | None = None
    last_error: str | None = None
    midday_last_decision: str = "午间快照调度尚未启动"
    midday_last_job_id: UUID | None = None
    midday_last_target_trade_date: date | None = None
    midday_next_check_at: datetime | None = None
    midday_last_error: str | None = None
    evidence_last_decision: str = "龙虎榜盘后调度尚未启动"
    evidence_last_job_id: UUID | None = None
    evidence_last_target_trade_date: date | None = None
    evidence_next_check_at: datetime | None = None
    evidence_last_error: str | None = None
    reference_last_decision: str = "跨市场目录周度观察尚未启动"
    reference_last_job_id: UUID | None = None
    reference_last_target_date: date | None = None
    reference_next_check_at: datetime | None = None
    reference_last_error: str | None = None
    capital_last_decision: str = "盘后资金证据调度尚未启动"
    capital_last_job_id: UUID | None = None
    capital_last_target_trade_date: date | None = None
    capital_next_check_at: datetime | None = None
    capital_last_error: str | None = None
    margin_last_decision: str = "次晨两融证据调度尚未启动"
    margin_last_job_id: UUID | None = None
    margin_last_target_trade_date: date | None = None
    margin_next_check_at: datetime | None = None
    margin_last_error: str | None = None
    linkage_last_decision: str = "指数与概念参考调度尚未启动"
    linkage_last_job_id: UUID | None = None
    linkage_last_target_date: date | None = None
    linkage_next_check_at: datetime | None = None
    linkage_last_error: str | None = None


class CredentialTestResult(BaseModel):
    provider: str
    ok: bool
    message: str
