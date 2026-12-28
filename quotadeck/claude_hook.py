"""Opt-in Claude Code statusline bridge. Never persist raw hook input."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .providers import parse_claude_status
from .storage import atomic_json, data_dir, read_json


def process_payload(data, root=None):
    if not isinstance(data, dict):
        raise ValueError("Invalid statusline payload")
    root = data_dir() if root is None else root
    snapshot = parse_claude_status(data)
    # Only the normalized, allowlisted snapshot reaches disk; no path/transcript/user identity.
    atomic_json(root / "claude-status.json", snapshot.to_dict())
    parts = []
    for metric in snapshot.metrics:
        if metric.remaining_percent is not None and not metric.expired():
            parts.append(f"{metric.title}: {metric.remaining_percent:.0f}% left")
    return (
        "QuotaDeck | " + " · ".join(parts)
        if parts
        else "QuotaDeck | usage not reported"
    )


def run_hook():
    try:
        # Claude Code provides bounded JSON on stdin. Discard excess without logging.
        raw = sys.stdin.buffer.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError
        print(process_payload(json.loads(raw)))
    except (ValueError, TypeError, OSError, AttributeError):
        print("QuotaDeck | unavailable")


def settings_path():
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return root / "settings.json"


def hook_command():
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).with_name("QuotaDeckHook.exe")
        if not exe.is_file():
            raise RuntimeError("QuotaDeckHook.exe not found in portable package")
        return subprocess.list2cmdline([str(exe), "claude-hook"])
    exe = (
        str(Path(sys.executable).with_name("python.exe"))
        if os.name == "nt"
        else sys.executable
    )
    return (
        subprocess.list2cmdline([exe, "-m", "quotadeck", "claude-hook"])
        if os.name == "nt"
        else f"{exe!r} -m quotadeck claude-hook"
    )


def install_hook(path=None, root=None, command=None):
    path = settings_path() if path is None else path
    root = data_dir() if root is None else root
    command = hook_command() if command is None else command
    try:
        data = read_json(path, 1_000_000)
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("Invalid Claude settings")
    existing = data.get("statusLine")
    desired = {"type": "command", "command": command}
    if existing == desired:
        return "already installed"
    if existing is not None:
        raise RuntimeError("Existing statusLine preserved; merge manually")
    if path.exists():
        # A local backup only, never provided to a remote service.
        atomic_json(root / f"claude-settings-backup-{int(time.time())}.json", data)
    data["statusLine"] = desired
    atomic_json(path, data)
    atomic_json(root / "hook-registration.json", {"command": command})
    return "installed; next Claude response updates usage"


def uninstall_hook(path=None, root=None):
    path = settings_path() if path is None else path
    root = data_dir() if root is None else root
    registration = read_json(root / "hook-registration.json", 100_000)
    data = read_json(path, 1_000_000)
    if data.get("statusLine") != {
        "type": "command",
        "command": registration.get("command"),
    }:
        raise RuntimeError("Claude statusLine changed; preserved")
    del data["statusLine"]
    atomic_json(path, data)
    return "removed"
