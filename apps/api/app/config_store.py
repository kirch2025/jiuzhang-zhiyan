import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, SecretStr

from .key_provider import KeyProviderError, MasterKeyProvider
from .system_settings_schemas import (
    AiModelInput,
    AiModelState,
    AutomationScheduleInput,
    AutomationScheduleState,
    DatabaseConnectionInput,
    DatabaseConnectionState,
    DataSourcesInput,
    DataSourcesState,
)


class StoredEnvelope(BaseModel):
    version: int = 1
    ciphertext: str
    updated_at: str


class ConfigStoreError(RuntimeError):
    """Raised when encrypted bootstrap configuration cannot be used."""


class EncryptedBootstrapStore:
    def __init__(self, config_dir: Path | None = None, master_key: str | None = None) -> None:
        default_dir = Path(__file__).resolve().parents[3] / "var" / "config"
        configured_dir = config_dir or Path(os.getenv("JIUZHANG_CONFIG_DIR", default_dir))
        self._path = configured_dir / "bootstrap-config.json"
        self._migration_path = configured_dir / "database-migration.json"
        self._data_sources_path = configured_dir / "data-sources.json"
        self._ai_model_path = configured_dir / "ai-model.json"
        self._automation_path = configured_dir / "automation-schedule.json"
        self._key_provider = MasterKeyProvider(configured_dir, master_key)

    def _cipher(self) -> Fernet:
        try:
            return Fernet(self._key_provider.get_or_create().encode("ascii"))
        except KeyProviderError as exc:
            raise ConfigStoreError("系统安全凭据服务不可用") from exc

    def save_database(self, config: DatabaseConnectionInput) -> DatabaseConnectionState:
        now = datetime.now(UTC).isoformat()
        payload = config.model_dump(mode="json")
        payload["password"] = config.password.get_secret_value()
        ciphertext = self._cipher().encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        envelope = StoredEnvelope(ciphertext=ciphertext.decode("ascii"), updated_at=now)

        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self._path.with_suffix(".tmp")
        temp_path.write_text(envelope.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temp_path, self._path)
        return self.state()

    def _read(self) -> tuple[DatabaseConnectionInput, StoredEnvelope] | None:
        if not self._path.exists():
            return None
        try:
            envelope = StoredEnvelope.model_validate_json(self._path.read_text("utf-8"))
            plaintext = self._cipher().decrypt(envelope.ciphertext.encode("ascii"))
            config = DatabaseConnectionInput.model_validate_json(plaintext)
            return config, envelope
        except (InvalidToken, ValueError, OSError) as exc:
            raise ConfigStoreError("无法读取已加密的数据库配置") from exc

    def state(self) -> DatabaseConnectionState:
        stored = self._read()
        if stored is None:
            return DatabaseConnectionState(configured=False)
        config, envelope = stored
        return DatabaseConnectionState(
            configured=True,
            host=config.host,
            port=config.port,
            username=config.username,
            database=config.database,
            sslmode=config.sslmode,
            password_configured=True,
            updated_at=envelope.updated_at,
        )

    def raw_database(self) -> dict[str, Any] | None:
        stored = self._read()
        if stored is None:
            return None
        config, _ = stored
        payload = config.model_dump(mode="json")
        payload["password"] = config.password.get_secret_value()
        return payload

    def save_migration_database(self, config: DatabaseConnectionInput) -> None:
        payload = config.model_dump(mode="json")
        payload["password"] = config.password.get_secret_value()
        self._write_encrypted(self._migration_path, payload)

    def raw_migration_database(self) -> dict[str, Any] | None:
        stored = self._read_encrypted(
            self._migration_path,
            "无法读取已加密的数据库迁移配置",
        )
        if stored is None:
            return None
        plaintext, _ = stored
        try:
            config = DatabaseConnectionInput.model_validate_json(plaintext)
        except ValueError as exc:
            raise ConfigStoreError("已保存的数据库迁移配置格式无效") from exc
        payload = config.model_dump(mode="json")
        payload["password"] = config.password.get_secret_value()
        return payload

    def _write_encrypted(self, path: Path, payload: dict[str, Any]) -> StoredEnvelope:
        now = datetime.now(UTC).isoformat()
        ciphertext = self._cipher().encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        envelope = StoredEnvelope(ciphertext=ciphertext.decode("ascii"), updated_at=now)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(f"{path.suffix}.tmp")
        temp_path.write_text(envelope.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temp_path, path)
        return envelope

    def _read_encrypted(
        self,
        path: Path,
        error_message: str,
    ) -> tuple[bytes, StoredEnvelope] | None:
        if not path.exists():
            return None
        try:
            envelope = StoredEnvelope.model_validate_json(path.read_text("utf-8"))
            plaintext = self._cipher().decrypt(envelope.ciphertext.encode("ascii"))
            return plaintext, envelope
        except (InvalidToken, ValueError, OSError) as exc:
            raise ConfigStoreError(error_message) from exc

    def save_data_sources(self, config: DataSourcesInput) -> DataSourcesState:
        payload = config.model_dump(mode="json")
        payload["tushare_token"] = config.tushare_token.get_secret_value()
        payload["tdx_access_key"] = config.tdx_access_key.get_secret_value()
        self._write_encrypted(self._data_sources_path, payload)
        return self.data_sources_state()

    def _read_data_sources(self) -> tuple[DataSourcesInput, StoredEnvelope] | None:
        stored = self._read_encrypted(
            self._data_sources_path,
            "无法读取已加密的数据源配置",
        )
        if stored is None:
            return None
        plaintext, envelope = stored
        try:
            return DataSourcesInput.model_validate_json(plaintext), envelope
        except ValueError as exc:
            raise ConfigStoreError("已保存的数据源配置格式无效") from exc

    def data_sources_state(self) -> DataSourcesState:
        stored = self._read_data_sources()
        if stored is None:
            return DataSourcesState(configured=False)
        config, envelope = stored
        return DataSourcesState(
            configured=True,
            tushare_token_configured=True,
            tdx_access_key_configured=True,
            akshare_enabled=config.akshare_enabled,
            priority=config.priority,
            updated_at=envelope.updated_at,
        )

    def raw_data_sources(self) -> dict[str, Any] | None:
        stored = self._read_data_sources()
        if stored is None:
            return None
        config, _ = stored
        payload = config.model_dump(mode="json")
        payload["tushare_token"] = config.tushare_token.get_secret_value()
        payload["tdx_access_key"] = config.tdx_access_key.get_secret_value()
        return payload

    def save_ai_model(self, config: AiModelInput) -> AiModelState:
        previous = self.raw_ai_model()
        payload = config.model_dump(mode="json", exclude={"api_key"})
        supplied_key = (
            config.api_key.get_secret_value().strip()
            if config.api_key is not None
            else ""
        )
        if supplied_key:
            payload["api_key"] = supplied_key
        elif (
            previous is not None
            and previous.get("api_key")
            and previous.get("provider") == config.provider
            and str(previous.get("base_url", "")).rstrip("/")
            == str(config.base_url).rstrip("/")
        ):
            payload["api_key"] = previous["api_key"]
        else:
            host = (config.base_url.host or "").lower()
            if host not in {"localhost", "127.0.0.1", "::1"}:
                raise ConfigStoreError("首次配置公网AI模型时必须提供API Key")
            payload["api_key"] = ""
        self._write_encrypted(self._ai_model_path, payload)
        return self.ai_model_state()

    def _read_ai_model(self) -> tuple[AiModelInput, StoredEnvelope] | None:
        stored = self._read_encrypted(
            self._ai_model_path,
            "无法读取已加密的AI模型配置",
        )
        if stored is None:
            return None
        plaintext, envelope = stored
        try:
            return AiModelInput.model_validate_json(plaintext), envelope
        except ValueError as exc:
            raise ConfigStoreError("已保存的AI模型配置格式无效") from exc

    def ai_model_state(self) -> AiModelState:
        stored = self._read_ai_model()
        if stored is None:
            return AiModelState(configured=False)
        config, envelope = stored
        return AiModelState(
            configured=True,
            provider=config.provider,
            provider_name=config.provider_name,
            protocol=config.protocol,
            base_url=str(config.base_url).rstrip("/"),
            model=config.model,
            api_key_configured=bool(
                config.api_key and config.api_key.get_secret_value().strip()
            ),
            updated_at=envelope.updated_at,
        )

    def raw_ai_model(self) -> dict[str, Any] | None:
        stored = self._read_ai_model()
        if stored is None:
            return None
        config, _ = stored
        payload = config.model_dump(mode="json", exclude={"api_key"})
        payload["base_url"] = str(config.base_url).rstrip("/")
        payload["api_key"] = (
            config.api_key.get_secret_value() if config.api_key is not None else ""
        )
        return payload

    def resolved_ai_model(self, config: AiModelInput) -> AiModelInput:
        """Resolve a masked update/test request against the encrypted active key."""

        if config.api_key is not None and config.api_key.get_secret_value().strip():
            return config
        previous = self.raw_ai_model()
        if (
            previous is None
            or not previous.get("api_key")
            or previous.get("provider") != config.provider
            or str(previous.get("base_url", "")).rstrip("/")
            != str(config.base_url).rstrip("/")
        ):
            return config
        return config.model_copy(update={"api_key": SecretStr(str(previous["api_key"]))})

    def save_automation_schedule(
        self,
        config: AutomationScheduleInput,
    ) -> AutomationScheduleState:
        envelope = self._write_encrypted(
            self._automation_path,
            config.model_dump(mode="json"),
        )
        return AutomationScheduleState(
            configured=True,
            updated_at=envelope.updated_at,
            **config.model_dump(),
        )

    def _read_automation_schedule(
        self,
    ) -> tuple[AutomationScheduleInput, StoredEnvelope] | None:
        stored = self._read_encrypted(
            self._automation_path,
            "无法读取已加密的自动任务配置",
        )
        if stored is None:
            return None
        plaintext, envelope = stored
        try:
            return AutomationScheduleInput.model_validate_json(plaintext), envelope
        except ValueError as exc:
            raise ConfigStoreError("已保存的自动任务配置格式无效") from exc

    def automation_schedule_state(self) -> AutomationScheduleState:
        stored = self._read_automation_schedule()
        if stored is None:
            return AutomationScheduleState()
        config, envelope = stored
        return AutomationScheduleState(
            configured=True,
            updated_at=envelope.updated_at,
            **config.model_dump(),
        )

    def raw_automation_schedule(self) -> dict[str, Any] | None:
        stored = self._read_automation_schedule()
        if stored is None:
            return None
        config, _ = stored
        return config.model_dump(mode="json")
