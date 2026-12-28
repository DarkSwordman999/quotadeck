"""Local non-secret configuration and cache; keys only in Windows Credential Manager."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from dataclasses import dataclass, asdict, field

from .model import Snapshot

APP_NAME = "QuotaDeck"
SERVICES = ("openrouter", "anthropic-admin")


def data_dir():
    return (
        Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share") / APP_NAME
    )


def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read_json(path: Path, max_bytes=8_000_000):
    with path.open("rb") as file:
        raw = file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("Local metadata exceeds size limit")
    return json.loads(raw.decode("utf-8-sig"))


@dataclass
class Settings:
    refresh_seconds: int = 120
    fcc_port: int = 8082
    always_on_top: bool = True
    language: str = "ru"
    fcc_display_provider: str = ""
    fcc_display_model: str = ""
    fcc_auto_probe_provider: str = ""
    enabled: dict = field(
        default_factory=lambda: {
            "codex": True,
            "claude": True,
            "fcc": True,
            "openrouter": False,
            "anthropic-admin": False,
        }
    )
    names: dict = field(
        default_factory=lambda: {
            "codex": "ChatGPT / Codex",
            "claude": "Claude Code",
            "fcc": "Free Claude Code",
            "openrouter": "OpenRouter",
            "anthropic-admin": "Claude Console API",
        }
    )

    @classmethod
    def load(cls, root: Path):
        default = cls()
        try:
            d = read_json(root / "settings.json", 100_000)
            if not isinstance(d, dict):
                return default
            if type(d.get("refresh_seconds")) is int:
                default.refresh_seconds = max(60, min(1800, d["refresh_seconds"]))
            if type(d.get("fcc_port")) is int and 1 <= d["fcc_port"] <= 65535:
                default.fcc_port = d["fcc_port"]
            if isinstance(d.get("always_on_top"), bool):
                default.always_on_top = d["always_on_top"]
            if d.get("language") in {"ru", "en"}:
                default.language = d["language"]
            for name in ("fcc_display_provider","fcc_display_model"):
                if isinstance(d.get(name),str):
                    setattr(default,name,d[name][:300])
            if d.get("fcc_auto_probe_provider") in ("","groq","mistral","sambanova"):
                default.fcc_auto_probe_provider=d["fcc_auto_probe_provider"]
            for key in default.enabled:
                if isinstance(d.get("enabled", {}), dict) and isinstance(
                    d["enabled"].get(key), bool
                ):
                    default.enabled[key] = d["enabled"][key]
                if isinstance(d.get("names", {}), dict) and isinstance(
                    d["names"].get(key), str
                ):
                    default.names[key] = d["names"][key][:80]
        except (OSError, ValueError, TypeError):
            pass
        return default

    def save(self, root):
        atomic_json(root / "settings.json", asdict(self))


class Vault:
    """No plaintext fallback, no reads of existing application credentials."""

    def _backend(self):
        if os.name != "nt":
            raise RuntimeError("Windows Credential Manager is required")
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()

    def get(self, service):
        if service not in SERVICES:
            raise ValueError("Unknown credential service")
        return self._backend().get_password(APP_NAME, service)

    def set(self, service, key):
        if service not in SERVICES or not key or len(key) > 8192:
            raise ValueError("Invalid credential")
        self._backend().set_password(APP_NAME, service, key)

    def delete(self, service):
        if service not in SERVICES:
            raise ValueError("Unknown credential service")
        backend = self._backend()
        if backend.get_password(APP_NAME, service) is not None:
            backend.delete_password(APP_NAME, service)


class Cache:
    def __init__(self, root):
        self.path = root / "observations.json"
        self.rows = {}

    def load(self):
        try:
            rows = read_json(self.path)
            self.rows = {
                key: Snapshot.from_dict(value)
                for key, value in rows.items()
                if key in Settings().enabled
            }
        except (OSError, ValueError, TypeError, AttributeError):
            self.rows = {}
        return {
            key: value.as_stale("Cached • refresh pending")
            for key, value in self.rows.items()
        }

    def update(self, results):
        for key, value in results.items():
            if value.status == "ok":
                if key=="fcc":
                    from .providers import retain_fcc_catalog
                    value=retain_fcc_catalog(value,self.rows.get(key))
                self.rows[key] = value
        atomic_json(self.path, {k: v.to_dict() for k, v in self.rows.items()})
