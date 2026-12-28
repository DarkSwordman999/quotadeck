"""Read-only adapters for actual quota sources. No generation requests."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import queue
import shutil
import subprocess
import threading
import time
import tomllib
import urllib.parse

from .http import get_json, ProviderError
from .model import Metric, Snapshot, ModelRow, label, num, timestamp, unavailable
from .storage import read_json


def parse_fcc(data):
    source = "FCC loopback /admin/api/status"
    if data.get("status") != "running":
        return unavailable("fcc", source, "FCC not running")
    active = label(data.get("model"), "unknown")
    catalog = data.get("cached_models", {})
    metrics = []
    rows = []
    providers = data.get("provider_status", [])
    if not isinstance(providers, list) or not isinstance(catalog, dict):
        raise ProviderError("unexpected FCC schema")
    for item in providers:
        if not isinstance(item, dict) or item.get("status") not in {
            "configured",
            "connected",
            "ready",
        }:
            continue
        pid = label(item.get("provider_id"))
        name = label(item.get("display_name"), pid)
        models = catalog.get(pid, [])
        if not isinstance(models, list):
            models = []
        # Local providers without cached models still appear as configured. No fictitious limits.
        metrics.append(
            Metric(
                name,
                scope=pid,
                unit="models",
                used=len(models),
                kind="catalog",
                note="Configured; token quota not exposed",
            )
        )
        if not models:
            rows.append(ModelRow(name, "Catalog unavailable", "configured", provider_id=pid))
        for model in models[:1000]:
            if isinstance(model, str):
                rows.append(
                    ModelRow(
                        name,
                        label(model),
                        "active"
                        if active == pid + "/" + model or active == model
                        else "catalog",
                        provider_id=pid,
                    )
                )
    return Snapshot(
        "fcc",
        "ok",
        source,
        metrics=tuple(metrics),
        models=tuple(rows),
        note=f"Selected route: {active}. Provider-specific quotas are not exposed by FCC.",
        active_model=active,
    )


def retain_fcc_catalog(current, previous):
    """Cold-start providers can retain known identifiers, never old live quotas."""
    if current.provider!="fcc" or current.status!="ok" or previous is None:
        return current
    missing={row.provider_id:row.provider for row in current.models
             if row.status=="configured" and row.provider_id}
    if not missing:
        return current
    recovered=[]
    for row in previous.models:
        if row.provider_id not in missing or row.status not in ("catalog","active"):
            continue
        recovered.append(ModelRow(missing[row.provider_id],row.model,"catalog",
                                  "Cached catalogue identifier; not confirmed in current FCC session",row.provider_id))
    if not recovered:
        return current
    recovered_ids={row.provider_id for row in recovered}
    rows=tuple(row for row in current.models if not (row.status=="configured" and row.provider_id in recovered_ids))
    return replace(current,models=rows+tuple(recovered),
                   note=current.note+" · Some model names are from cached catalogue; no quota inferred.")


def collect_fcc(port=8082):
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ProviderError("invalid port")
    return parse_fcc(get_json(f"http://127.0.0.1:{port}/admin/api/status", timeout=4))


def parse_codex(data):
    src = "Codex app-server account/rateLimits/read"
    items = data.get("rateLimitsByLimitId")
    if not isinstance(items, dict) or not items:
        first = data.get("rateLimits")
        items = (
            {label(first.get("limitId"), "codex"): first}
            if isinstance(first, dict)
            else {}
        )
    metrics = []
    plan = ""
    for key, entry in items.items():
        if not isinstance(entry, dict):
            continue
        scope = label(
            entry.get("limitName"), label(entry.get("limitId"), label(key, "codex"))
        )
        plan = label(entry.get("planType"), plan)
        for window in ("primary", "secondary"):
            v = entry.get(window)
            if not isinstance(v, dict) or num(v.get("usedPercent")) is None:
                continue
            duration = num(v.get("windowDurationMins"))
            name = (
                f"{duration / 60:g}h window"
                if duration and duration < 1440
                else f"{duration / 1440:g}d window"
                if duration
                else f"{window} window"
            )
            metrics.append(
                Metric.percent(
                    name,
                    scope,
                    v.get("usedPercent"),
                    v.get("resetsAt"),
                    note="Account/provider window, not raw token balance",
                )
            )
        cap = entry.get("individualLimit")
        if isinstance(cap, dict) and cap.get("limit") == "unlimited":
            metrics.append(
                Metric(
                    "Spend",
                    scope,
                    label(cap.get("unit"), "USD"),
                    used=num(cap.get("used")),
                    kind="unlimited",
                )
            )
        elif isinstance(cap, dict) and num(cap.get("limit")) is not None:
            limit = num(cap.get("limit"))
            used = num(cap.get("used"))
            if used is not None:
                metrics.append(
                    Metric(
                        "Spend",
                        scope,
                        label(cap.get("unit"), "USD"),
                        used,
                        limit,
                        max(0.0, limit - used),
                        timestamp(cap.get("resetsAt")),
                        "quota",
                        "Provider spend cap",
                    )
                )
    if not metrics:
        return unavailable("codex", src, "Provider did not return quota windows")
    return Snapshot(
        "codex",
        "ok",
        src,
        metrics=tuple(metrics),
        note=f"Plan: {plan or 'not supplied'}. Quota windows are shared unless the server names another scope.",
        plan=plan,
    )


def _first_party_codex():
    # Check only configuration routing, never credentials, chats or conversation logs.
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if path.exists():
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
            profile = data.get("profiles", {}).get(data.get("profile"), {})
            selected = profile.get(
                "model_provider", data.get("model_provider", "openai")
            )
            if selected != "openai":
                raise ProviderError(
                    "Custom Codex provider; first-party account not queried"
                )
        except (OSError, ValueError, AttributeError):
            raise ProviderError("Cannot verify Codex routing") from None


def collect_codex(timeout=16):
    _first_party_codex()
    executable = shutil.which("codex")
    if not executable:
        raise ProviderError("Codex CLI not installed")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        [executable, "app-server", "--listen", "stdio://"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
        cwd=Path.home(),
    )
    messages = queue.Queue(maxsize=256)

    def reader():
        for line in proc.stdout:
            try:
                message = json.loads(line)
                if isinstance(message, dict) and message.get("id") in {1, 2}:
                    messages.put_nowait(message)
            except (ValueError, queue.Full):
                pass

    threading.Thread(target=reader, daemon=True).start()

    def send(data):
        proc.stdin.write(json.dumps(data) + "\n")
        proc.stdin.flush()

    def wait(request_id):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                msg = messages.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                break
            if msg.get("id") == request_id:
                if "error" in msg:
                    raise ProviderError("Codex read unavailable")
                return msg.get("result") or {}
        raise ProviderError("Codex response timed out")

    try:
        send(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "quotadeck",
                        "title": "QuotaDeck",
                        "version": "0.2.4",
                    },
                    "capabilities": {"experimentalApi": False},
                },
            }
        )
        wait(1)
        send({"method": "initialized", "params": {}})
        send({"id": 2, "method": "account/rateLimits/read", "params": None})
        return parse_codex(wait(2))
    except (BrokenPipeError, OSError):
        raise ProviderError("Codex local process unavailable") from None
    finally:
        if proc.stdin:
            try:
                proc.stdin.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def parse_claude_status(data, observed=None):
    """Allowlisted numeric snapshot of official statusline stdin."""
    rate = data.get("rate_limits") if isinstance(data.get("rate_limits"), dict) else {}
    metrics = []
    for key, title in (
        ("five_hour", "5h window"),
        ("seven_day", "7d window"),
        ("spend_limit", "Gateway spend"),
    ):
        v = rate.get(key)
        if not isinstance(v, dict):
            continue
        if (
            key == "spend_limit"
            and num(v.get("limit_usd")) is not None
            and num(v.get("used_usd")) is not None
        ):
            cap = num(v["limit_usd"])
            used = num(v["used_usd"])
            metrics.append(
                Metric(
                    title,
                    "account",
                    "USD",
                    used,
                    cap,
                    max(0.0, cap - used),
                    timestamp(v.get("resets_at")),
                    "quota",
                    "Estimated gateway spend",
                )
            )
        elif num(v.get("used_percentage")) is not None:
            metrics.append(
                Metric.percent(
                    title, "account", v["used_percentage"], v.get("resets_at")
                )
            )
    context = (
        data.get("context_window")
        if isinstance(data.get("context_window"), dict)
        else {}
    )
    # Full model context is distinct from auto-compaction percentage and subscription.
    # Do not multiply a rounded provider percentage by a guessed token limit.
    cap = num(context.get("context_window_size"))
    usage = context.get("current_usage")
    used = num(context.get("total_input_tokens"))
    if used is None and isinstance(usage, dict):
        pieces = [num(usage.get(k)) for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"
        )]
        if all(x is not None for x in pieces):
            used = sum(pieces)
    if cap is not None and cap > 0 and used is not None and (
        used > 0 or isinstance(usage, dict) and any(num(v) for v in usage.values())
    ):
        metrics.append(Metric(
            "Context window", "current session", "tokens",
            used=used, limit=cap, remaining=max(0.0,cap-used),
            kind="context", note="Full model context; not subscription quota",
        ))
    elif num(context.get("used_percentage")) is not None:
        metrics.append(Metric.percent(
            "Context window", "current session", context["used_percentage"],
            kind="context", note="Reported context/compaction percentage; exact tokens unavailable",
        ))
    if isinstance(usage, dict):
        for field,title in (
            ("input_tokens","Current input tokens"),
            ("cache_creation_input_tokens","Cache creation tokens"),
            ("cache_read_input_tokens","Cache read tokens"),
            ("output_tokens","Last response output tokens"),
        ):
            n=num(usage.get(field))
            if n is not None:
                metrics.append(Metric(title,"current session","tokens",used=n,kind="usage",
                                      note="Most recent API response; not quota"))

    model = data.get("model") if isinstance(data.get("model"), dict) else {}
    name = label(model.get("id"), label(model.get("display_name"), "current model"))
    return Snapshot(
        "claude",
        "ok" if metrics else "unavailable",
        "Claude Code statusline",
        observed_at=time.time() if observed is None else observed,
        metrics=tuple(metrics),
        models=(
            ModelRow(
                "Claude Code",
                name,
                "active",
                "Model context / shared subscription windows",
            ),
        ),
        note="Updated after a Claude Code response. Missing subscription windows are not zero.",
        active_model=name,
    )


def collect_claude(root):
    path = root / "claude-status.json"
    try:
        data = read_json(path, 100_000)
        snapshot = Snapshot.from_dict(data)
        if snapshot.provider != "claude":
            raise ValueError("wrong source")
        if time.time() - snapshot.observed_at > 300:
            return snapshot.as_stale(
                "Last Claude session update is older than five minutes"
            )
        return snapshot
    except (OSError, ValueError, TypeError, AttributeError):
        return unavailable(
            "claude",
            "Claude Code statusline",
            "Awaiting a statusline event; no inference sent",
        )


def parse_openrouter(data):
    d = data.get("data")
    if not isinstance(d, dict):
        raise ProviderError("invalid key metadata")
    metrics = []
    limit = num(d.get("limit"))
    remaining = num(d.get("limit_remaining"))
    if limit is not None and remaining is not None:
        period = label(d.get("limit_reset"), "all-time")
        metrics.append(
            Metric(
                "Key spend cap",
                period,
                "USD",
                max(0.0, limit - remaining),
                limit,
                remaining,
                kind="quota",
            )
        )
    elif d.get("limit") is None:
        metrics.append(
            Metric(
                "Key spend cap",
                "key",
                "USD",
                used=num(d.get("usage")),
                kind="unlimited",
                note="No key-specific cap; not account balance",
            )
        )
    for name in ("usage", "usage_daily", "usage_weekly", "usage_monthly"):
        used = num(d.get(name))
        if used is not None:
            metrics.append(
                Metric(
                    name.replace("_", " ").title(),
                    "key",
                    "USD",
                    used=used,
                    kind="usage",
                )
            )
    fr = d.get("free_model_daily_requests")
    if isinstance(fr, dict):
        remaining = num(fr.get("remaining"))
        limit = num(fr.get("limit"))
        if remaining is not None and limit is not None:
            metrics.append(
                Metric(
                    "Free model requests",
                    "daily",
                    "requests",
                    num(fr.get("used")),
                    limit,
                    remaining,
                    kind="quota",
                )
            )
    return Snapshot(
        "openrouter",
        "ok",
        "OpenRouter GET /api/v1/key",
        metrics=tuple(metrics),
        note="Key-scoped spend and available reported request count; not raw token quota",
    )


def collect_openrouter(key):
    if not key:
        return unavailable("openrouter", "OpenRouter API", "API key not configured")
    return parse_openrouter(
        get_json("https://openrouter.ai/api/v1/key", {"Authorization": "Bearer " + key})
    )


def parse_anthropic_usage(pages):
    totals = defaultdict(lambda: [0, 0, 0])
    for page in pages:
        if not isinstance(page.get("data"), list):
            raise ProviderError("invalid usage response")
        for bucket in page["data"]:
            for row in bucket.get("results", []):
                model = label(row.get("model"), "unattributed")

                def count(name):
                    return int(num(row.get(name)) or 0)

                cache = row.get("cache_creation") or {}
                creation = int(
                    sum(
                        num(cache.get(k)) or 0
                        for k in (
                            "ephemeral_5m_input_tokens",
                            "ephemeral_1h_input_tokens",
                        )
                    )
                )
                if not cache:
                    creation = count("cache_creation_input_tokens")
                totals[model][0] += count("uncached_input_tokens")
                totals[model][1] += count("cache_read_input_tokens") + creation
                totals[model][2] += count("output_tokens")
    metrics = tuple(
        Metric(
            model,
            "last 7 completed UTC days",
            "tokens",
            used=sum(counts),
            kind="usage",
            note=f"Uncached input {counts[0]:,}; cache read/write {counts[1]:,}; output {counts[2]:,}",
        )
        for model, counts in sorted(totals.items())
    )
    return Snapshot(
        "anthropic-admin",
        "ok",
        "Anthropic organization usage API",
        metrics=metrics,
        note="Actual reported API consumption, not the consumer Claude subscription or remaining capacity",
    )


def collect_anthropic_admin(key):
    if not key:
        return unavailable(
            "anthropic-admin", "Anthropic Admin API", "Admin API key not configured"
        )
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    params = {
        "starting_at": (now - timedelta(days=7)).isoformat(),
        "ending_at": now.isoformat(),
        "bucket_width": "1d",
        "group_by[]": "model",
        "limit": 7,
    }
    pages = []
    seen = set()
    for _ in range(10):
        data = get_json(
            "https://api.anthropic.com/v1/organizations/usage_report/messages?"
            + urllib.parse.urlencode(params),
            {"x-api-key": key, "anthropic-version": "2026-10-21"},
        )
        pages.append(data)
        if not data.get("has_more"):
            return parse_anthropic_usage(pages)
        cursor = data.get("next_page")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise ProviderError("invalid pagination")
        seen.add(cursor)
        params["page"] = cursor
    raise ProviderError("usage response exceeds pagination limit")
