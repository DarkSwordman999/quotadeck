"""Opt-in FCC observations: only documented numeric response headers, never secrets."""
from dataclasses import replace
from datetime import datetime, timezone
from threading import Lock
import hashlib
import re
import time

from .model import Metric, ModelRow
from .storage import atomic_json, read_json

HOSTS = {"api.groq.com": "groq", "api.sambanova.ai": "sambanova",
         "api.mistral.ai": "mistral", "api.eu.mistral.ai": "mistral",
         "api.us.mistral.ai": "mistral"}
WINDOWS = {
    "groq": (("requests", "RPD", "requests"), ("tokens", "TPM", "tokens")),
    "sambanova": (("requests", "RPM", "requests"), ("requests-day", "RPD", "requests")),
    "mistral": (("req-second", "RPS", "requests"), ("requests-second", "RPS", "requests"),
                ("requests-minute", "RPM", "requests"), ("tokens-minute", "TPM", "tokens"),
                ("tokens-month", "Tokens / month", "tokens")),
}
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,159}\Z")
COUNT = re.compile(r"[0-9]{1,15}\Z")
FILE = re.compile(r"[a-f0-9]{32}\.json\Z")
TTL = 60
_WRITE_LOCK = Lock()


def parse_reset(raw):
    """Groq/SambaNova relative duration; unknown formats stay unknown."""
    if not isinstance(raw, str) or not raw or len(raw)>40:
        return None
    match = re.fullmatch(r"(?:(\d+(?:\.\d+)?)d)?(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?", raw)
    if not match or not any(match.groups()):
        return None
    total = sum(float(v or 0)*mul for v,mul in zip(match.groups(), (86400,3600,60,1)))
    return total if 0 <= total <= 31*86400 else None


def parse_rate_headers(provider, model, headers, observed_at):
    if provider not in WINDOWS or not isinstance(model,str) or not MODEL.fullmatch(model):
        return ()
    metrics=[]
    for suffix,title,unit in WINDOWS[provider]:
        prefix="x-ratelimit-"
        limit=headers.get(prefix+"limit-"+suffix)
        remaining=headers.get(prefix+"remaining-"+suffix)
        if not isinstance(limit,str) or not isinstance(remaining,str) or not COUNT.fullmatch(limit) or not COUNT.fullmatch(remaining):
            continue
        limit,remaining=int(limit),int(remaining)
        if limit<=0 or remaining>limit:
            continue
        reset=parse_reset(headers.get(prefix+"reset-"+suffix)) if provider in ("groq","sambanova") else None
        stamp=datetime.fromtimestamp(observed_at,timezone.utc).strftime("%H:%M:%S UTC")
        note=f"Observed upstream header at {stamp}; provider pool may be shared; not a subscription balance."
        metrics.append(Metric(title, f"{provider}/{model}", unit, limit-remaining, limit, remaining,
                              int(observed_at+reset) if reset is not None else None,
                              "quota", note, observed_at+TTL, observed_at))
    # Mistral aliases can occur together. Prefer the first reported window.
    return tuple({m.title:m for m in reversed(metrics)}.values())


def _filename(provider, model):
    return hashlib.sha256(f"{provider}/{model}".encode()).hexdigest()[:32]+".json"


def save_observation(root, provider, model, headers, observed_at=None):
    observed_at=time.time() if observed_at is None else observed_at
    metrics=parse_rate_headers(provider,model,headers,observed_at)
    if not metrics:
        return False
    # Persist only selected numeric fields; re-validate on read. No raw headers.
    selected={}
    for suffix,_,_ in WINDOWS[provider]:
        for kind in ("limit","remaining","reset"):
            key=f"x-ratelimit-{kind}-{suffix}"
            value=headers.get(key)
            if isinstance(value,str) and (COUNT.fullmatch(value) if kind != "reset" else parse_reset(value) is not None):
                selected[key]=value
    path=root/"observed-rate-limits"/_filename(provider,model)
    with _WRITE_LOCK:
        try:
            if read_json(path,8000).get("observed_at",0)>observed_at:
                return False
        except (OSError,ValueError,TypeError,AttributeError):
            pass
        atomic_json(path,{"provider":provider,"model":model,"observed_at":observed_at,"headers":selected})
    return True


def merge_observations(snapshot, root, now=None):
    if snapshot is None or snapshot.provider!="fcc":
        return snapshot
    now=time.time() if now is None else now
    metrics=list(snapshot.metrics)
    rows=list(snapshot.models)
    configured={r.provider_id:r.provider for r in rows if r.provider_id}
    keys={(r.provider_id,r.model) for r in rows}
    directory=root/"observed-rate-limits"
    try:
        # Sort deterministically and cap file count; no recursive walk.
        paths=sorted(directory.glob("*.json"))[:1000]
    except OSError:
        return snapshot
    for path in paths:
        try:
            if path.is_symlink() or not FILE.fullmatch(path.name):
                continue
            record=read_json(path,8000)
            provider,model,at=record["provider"],record["model"],record["observed_at"]
            if provider not in configured or provider not in WINDOWS or not isinstance(model,str) or not MODEL.fullmatch(model):
                continue
            if type(at) not in (int,float) or not now-86400 <= at <= now+2 or path.name!=_filename(provider,model):
                continue
            observed=parse_rate_headers(provider,model,record["headers"],at)
            if not observed:
                continue
            # A past observation is never promoted into a fresh snapshot.
            metrics.extend(observed)
            if (provider,model) not in keys:
                rows.append(ModelRow(configured[provider],model,"catalog","Observed normal upstream traffic; pool may be shared",provider))
                keys.add((provider,model))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
            continue
    return replace(snapshot,metrics=tuple(metrics),models=tuple(rows))
