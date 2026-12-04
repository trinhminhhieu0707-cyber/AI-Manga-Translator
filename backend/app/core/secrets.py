"""
OS Keyring-backed SecretStore abstraction for API keys.

- Production/runtime uses `KeyringSecretStore` (Windows Credential Manager via `keyring`).
- Tests use `InMemorySecretStore` so unit/API tests never touch real OS credentials.
- Keys are NEVER written to DB, .env, project files, logs, or API responses.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from typing import Dict, Optional


class SecretStoreError(RuntimeError):
    """Raised when the OS keyring backend is unavailable or fails."""


class SecretStore(ABC):
    @abstractmethod
    def get_secret(self, key_name: str) -> Optional[str]:
        """Return stored secret or None if not set."""

    @abstractmethod
    def set_secret(self, key_name: str, value: str) -> None:
        """Persist secret securely."""

    @abstractmethod
    def delete_secret(self, key_name: str) -> None:
        """Remove stored secret if present."""

    @abstractmethod
    def has_secret(self, key_name: str) -> bool:
        """Return True when a non-empty secret exists."""

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Check whether the secret backend is usable on this host."""


class KeyringSecretStore(SecretStore):
    """Windows Credential Manager / OS keyring secret store."""

    def __init__(self, service_name: str = "ai-comic-translator") -> None:
        self.service_name = service_name

    def _require_keyring(self):
        try:
            import keyring  # type: ignore
            from keyring.errors import NoKeyringError  # type: ignore
        except Exception as exc:
            raise SecretStoreError(f"Keyring library is not available: {exc}") from exc
        return keyring, NoKeyringError

    def is_available(self) -> tuple[bool, str]:
        try:
            keyring, NoKeyringError = self._require_keyring()
            backend = keyring.get_keyring()
            backend_name = type(backend).__name__
            if "FailKeyring" in backend_name or "NullKeyring" in backend_name:
                return False, f"OS keyring backend unavailable ({backend_name})."
            return True, f"OS keyring ready ({backend_name})."
        except Exception as exc:
            return False, f"OS keyring unavailable: {exc}"

    def get_secret(self, key_name: str) -> Optional[str]:
        keyring, _ = self._require_keyring()
        try:
            val = keyring.get_password(self.service_name, key_name)
        except Exception as exc:
            raise SecretStoreError("Failed to read secret from OS keyring.") from exc
        return val if val else None

    def set_secret(self, key_name: str, value: str) -> None:
        if not value or not value.strip():
            raise ValueError("Secret value must not be empty.")
        keyring, _ = self._require_keyring()
        try:
            keyring.set_password(self.service_name, key_name, value.strip())
        except Exception as exc:
            raise SecretStoreError("Failed to save secret to OS keyring.") from exc

    def delete_secret(self, key_name: str) -> None:
        keyring, _ = self._require_keyring()
        try:
            existing = keyring.get_password(self.service_name, key_name)
            if existing is not None:
                keyring.delete_password(self.service_name, key_name)
        except Exception:
            # Best-effort delete
            pass

    def has_secret(self, key_name: str) -> bool:
        try:
            val = self.get_secret(key_name)
            return bool(val and val.strip())
        except SecretStoreError:
            return False


class InMemorySecretStore(SecretStore):
    """Thread-safe in-memory secret store strictly for automated tests."""

    def __init__(self, initial: Optional[Dict[str, str]] = None, available: bool = True) -> None:
        self._lock = threading.Lock()
        self._data: Dict[str, str] = dict(initial or {})
        self._available = available

    def is_available(self) -> tuple[bool, str]:
        if not self._available:
            return False, "In-memory test keyring disabled."
        return True, "InMemorySecretStore ready (test double)."

    def get_secret(self, key_name: str) -> Optional[str]:
        if not self._available:
            raise SecretStoreError("In-memory test keyring disabled.")
        with self._lock:
            val = self._data.get(key_name)
            return val if val else None

    def set_secret(self, key_name: str, value: str) -> None:
        if not self._available:
            raise SecretStoreError("In-memory test keyring disabled.")
        if not value or not value.strip():
            raise ValueError("Secret value must not be empty.")
        with self._lock:
            self._data[key_name] = value.strip()

    def delete_secret(self, key_name: str) -> None:
        with self._lock:
            self._data.pop(key_name, None)

    def has_secret(self, key_name: str) -> bool:
        if not self._available:
            return False
        with self._lock:
            val = self._data.get(key_name)
            return bool(val and val.strip())


_DEFAULT_STORE_LOCK = threading.Lock()
_DEFAULT_STORE: Optional[SecretStore] = None


def get_secret_store(service_name: str = "ai-comic-translator") -> SecretStore:
    global _DEFAULT_STORE
    with _DEFAULT_STORE_LOCK:
        if _DEFAULT_STORE is None or (
            isinstance(_DEFAULT_STORE, KeyringSecretStore)
            and _DEFAULT_STORE.service_name != service_name
        ):
            _DEFAULT_STORE = KeyringSecretStore(service_name=service_name)
        return _DEFAULT_STORE


def set_secret_store_for_tests(store: Optional[SecretStore]) -> None:
    """Override the process-wide SecretStore (pass None to restore default)."""
    global _DEFAULT_STORE
    with _DEFAULT_STORE_LOCK:
        _DEFAULT_STORE = store


def redact_secrets(text: str, secrets: Optional[list[Optional[str]]] = None) -> str:
    """Scrub any known API key substrings from error messages or logs."""
    if not text:
        return text
    out = text
    for s in secrets or []:
        if s and len(s) >= 6:
            out = out.replace(s, "[REDACTED_KEY]")
    return out

