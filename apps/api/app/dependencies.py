from .config_store import EncryptedBootstrapStore


def get_store() -> EncryptedBootstrapStore:
    return EncryptedBootstrapStore()
