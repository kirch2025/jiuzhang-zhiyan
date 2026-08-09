# mypy: ignore-errors

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

from cryptography.fernet import Fernet

CRYPTPROTECT_LOCAL_MACHINE = 0x4


class KeyProviderError(RuntimeError):
    """Raised when the system master key cannot be loaded or created."""


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _protect_windows(data: bytes, *, machine_scope: bool = True) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    source_buffer = ctypes.create_string_buffer(data)
    source = _DataBlob(
        len(data),
        ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_byte)),
    )
    protected = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(source),
        "九章智研系统主密钥",
        None,
        None,
        None,
        CRYPTPROTECT_LOCAL_MACHINE if machine_scope else 0,
        ctypes.byref(protected),
    )
    if not ok:
        raise KeyProviderError("Windows安全存储写入失败")
    try:
        return ctypes.string_at(protected.pbData, protected.cbData)
    finally:
        kernel32.LocalFree(protected.pbData)


def _unprotect_windows(data: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    source_buffer = ctypes.create_string_buffer(data)
    source = _DataBlob(
        len(data),
        ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_byte)),
    )
    plaintext = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(source),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(plaintext),
    )
    if not ok:
        raise KeyProviderError("Windows安全存储读取失败")
    try:
        return ctypes.string_at(plaintext.pbData, plaintext.cbData)
    finally:
        kernel32.LocalFree(plaintext.pbData)


class MasterKeyProvider:
    def __init__(self, config_dir: Path, explicit_key: str | None = None) -> None:
        self._config_dir = config_dir
        self._explicit_key = explicit_key or os.getenv("JIUZHANG_MASTER_KEY")

    def get_or_create(self) -> str:
        if self._explicit_key:
            return self._validate(self._explicit_key)

        self._config_dir.mkdir(parents=True, exist_ok=True)
        key_path = self._config_dir / ("master-key.dpapi" if os.name == "nt" else "master.key")

        if key_path.exists():
            stored = key_path.read_bytes()
            key = _unprotect_windows(stored) if os.name == "nt" else stored
            return self._validate(key.decode("ascii"))

        generated = Fernet.generate_key()
        stored = _protect_windows(generated, machine_scope=True) if os.name == "nt" else generated
        temp_path = key_path.with_suffix(f"{key_path.suffix}.tmp")
        temp_path.write_bytes(stored)
        if os.name != "nt":
            temp_path.chmod(0o600)
        os.replace(temp_path, key_path)
        return generated.decode("ascii")

    @staticmethod
    def _validate(key: str) -> str:
        try:
            Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise KeyProviderError("系统安全凭据格式无效") from exc
        return key
