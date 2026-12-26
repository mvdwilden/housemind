"""Encrypted keys for AI providers (B-19, E15.9).

Keys are stored encrypted in the App data, so they travel with the (encrypted) Home Assistant
backup and a restore on new hardware just works. What opens them is kept beside them, as the
privacy statement says: who has the App's data or a backup can read them. They never appear in
logs, exports or the diagnostics package.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_LOGGER = logging.getLogger(__name__)


def _write(path: Path, data: bytes) -> None:
    """In one step, and never readable for others: a power cut halfway once left half a key, and
    then no key opens at all (audit P3-12)."""
    fresh = path.with_name(path.name + ".new")
    fresh.unlink(missing_ok=True)
    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(fresh, path)


class KeyStore:
    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._key_file = directory / "key"
        self._store_file = directory / "store"

    def __repr__(self) -> str:
        return "KeyStore(…)"

    def _fernet(self) -> Fernet:
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            return Fernet(self._key_file.read_bytes())
        except FileNotFoundError:
            pass
        except ValueError:
            _LOGGER.error(
                "The file that opens the AI keys is damaged; they must be filled in again"
            )
        _write(self._key_file, Fernet.generate_key())
        return Fernet(self._key_file.read_bytes())

    def _load(self) -> dict[str, str]:
        if not self._store_file.exists():
            return {}
        try:
            data = json.loads(self._fernet().decrypt(self._store_file.read_bytes()))
            return {str(k): str(v) for k, v in data.items()}
        except (InvalidToken, ValueError, AttributeError):
            return {}

    def get(self, name: str) -> str | None:
        return self._load().get(name)

    def set(self, name: str, value: str | None) -> None:
        data = self._load()
        if value:
            data[name] = value
        else:
            data.pop(name, None)
        _write(self._store_file, self._fernet().encrypt(json.dumps(data).encode()))

    def has(self, name: str) -> bool:
        return name in self._load()
