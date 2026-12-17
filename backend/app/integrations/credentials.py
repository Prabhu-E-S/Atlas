"""Secure OS-backed credential storage (Windows Credential Manager + isolated fallback)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class CredentialBackendProtocol(Protocol):
    """Pluggable secret storage backend keeping credentials out of DB, logs, and frontend."""

    backend_name: str

    def set_secret(self, service: str, account: str, value: str) -> str: ...
    def get_secret(self, service: str, account: str) -> str | None: ...
    def delete_secret(self, service: str, account: str) -> None: ...


@dataclass(frozen=True, slots=True)
class CredentialSummary:
    """Redacted view of a stored credential (never exposes secret text)."""

    configured: bool
    masked_hint: str | None
    credential_ref: str | None
    backend: str


def mask_token_hint(token: str | None) -> str | None:
    """Return a short non-sensitive hint preserving only token prefix and last 4 characters."""
    if not token or not token.strip():
        return None
    cleaned = token.strip()
    if len(cleaned) <= 8:
        return "••••"
    prefix = cleaned[:4] if "_" in cleaned[:12] else ""
    return f"{prefix}••••{cleaned[-4:]}"


class KeyringCredentialBackend:
    """Uses Python keyring (Windows Credential Locker on Windows)."""

    backend_name = "windows_credential_manager"

    def set_secret(self, service: str, account: str, value: str) -> str:
        import keyring

        keyring.set_password(service, account, value)
        return f"wincred://{service}/{account}"

    def get_secret(self, service: str, account: str) -> str | None:
        import keyring

        return keyring.get_password(service, account)

    def delete_secret(self, service: str, account: str) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(service, account)
        except PasswordDeleteError:
            pass


class RestrictedFileCredentialBackend:
    """Gitignored local file fallback inside data_dir/.secrets when keyring is disabled."""

    backend_name = "restricted_local_secrets_file"

    def __init__(self, secrets_dir: Path) -> None:
        self._secrets_dir = secrets_dir

    def _path(self, service: str, account: str) -> Path:
        safe_service = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in service)
        safe_acc = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in account)
        return self._secrets_dir / f"{safe_service}__{safe_acc}.json"

    def set_secret(self, service: str, account: str, value: str) -> str:
        self._secrets_dir.mkdir(parents=True, exist_ok=True)
        path = self._path(service, account)
        payload = {"service": service, "account": account, "secret": value}
        path.write_text(json.dumps(payload), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return f"file://{path.name}"

    def get_secret(self, service: str, account: str) -> str | None:
        path = self._path(service, account)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            val = data.get("secret")
            return str(val) if val else None
        except Exception:
            return None

    def delete_secret(self, service: str, account: str) -> None:
        path = self._path(service, account)
        if path.is_file():
            path.unlink(missing_ok=True)


class InMemoryCredentialBackend:
    """Ephemeral in-memory store strictly for automated tests without mutating host vault."""

    backend_name = "in_memory_test_vault"

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], str] = {}

    def set_secret(self, service: str, account: str, value: str) -> str:
        self._items[(service, account)] = value
        return f"memory://{service}/{account}"

    def get_secret(self, service: str, account: str) -> str | None:
        return self._items.get((service, account))

    def delete_secret(self, service: str, account: str) -> None:
        self._items.pop((service, account), None)


class CredentialStore:
    """Facade routing OS keyring storage with safe restricted fallback cleanly."""

    def __init__(
        self,
        *,
        data_dir: Path,
        prefer_os_keyring: bool = True,
        backend: CredentialBackendProtocol | None = None,
    ) -> None:
        self._file_fallback = RestrictedFileCredentialBackend(data_dir / ".secrets")
        if backend is not None:
            self._primary: CredentialBackendProtocol = backend
        elif prefer_os_keyring:
            self._primary = KeyringCredentialBackend()
        else:
            self._primary = self._file_fallback

    def save(self, *, provider: str, account: str, secret: str) -> tuple[str, str]:
        """Store secret safely and return (credential_ref, backend_name)."""
        service = f"atlas.integrations.{provider}"
        try:
            ref = self._primary.set_secret(service, account, secret)
            return ref, self._primary.backend_name
        except Exception:
            ref = self._file_fallback.set_secret(service, account, secret)
            return ref, self._file_fallback.backend_name

    def load(self, *, provider: str, account: str) -> str | None:
        service = f"atlas.integrations.{provider}"
        try:
            val = self._primary.get_secret(service, account)
            if val:
                return val
        except Exception:
            pass
        return self._file_fallback.get_secret(service, account)

    def delete(self, *, provider: str, account: str) -> None:
        service = f"atlas.integrations.{provider}"
        try:
            self._primary.delete_secret(service, account)
        except Exception:
            pass
        self._file_fallback.delete_secret(service, account)

    def summarize(self, *, provider: str, account: str) -> CredentialSummary:
        secret = self.load(provider=provider, account=account)
        if not secret:
            return CredentialSummary(
                configured=False,
                masked_hint=None,
                credential_ref=None,
                backend=self._primary.backend_name,
            )
        service = f"atlas.integrations.{provider}"
        return CredentialSummary(
            configured=True,
            masked_hint=mask_token_hint(secret),
            credential_ref=f"{self._primary.backend_name}://{service}/{account}",
            backend=self._primary.backend_name,
        )
