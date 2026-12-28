"""Opt-in bounded background tests; never a source of invented quotas."""
from datetime import datetime, timezone
import http.client
import json
import os
import re
import time

from .storage import atomic_json, read_json
from .telemetry import MODEL

PROVIDERS=("groq","mistral","sambanova")
INTERVAL=20*60
DAILY_LIMIT=6
TEXT_MODELS={
    "groq": re.compile(r"(?:allam-|openai/gpt-oss-(?:20b|120b)$|qwen/qwen|llama-|meta-llama/llama-[^/]+(?:instruct|versatile))",re.I),
    "mistral":re.compile(r"(?:mistral-(?:small|medium|large)(?:-|$)|ministral-|magistral-|devstral-)",re.I),
    "sambanova":re.compile(r"(?:GLM-|MiniMax-|gemma-|gpt-oss-|DeepSeek-|Meta-Llama-|Qwen)",re.I),
}


def eligible_scopes(snapshot,provider):
    if snapshot is None or snapshot.provider!="fcc" or snapshot.status!="ok" or snapshot.stale or provider not in TEXT_MODELS:
        return ()
    return tuple(sorted({r.provider_id+"/"+r.model for r in snapshot.models
                         if r.provider_id==provider and r.status in ("catalog","active")
                         and not r.note.startswith("Cached catalogue")
                         and MODEL.fullmatch(r.model) and TEXT_MODELS[provider].match(r.model)
                         and not any(word in r.model.casefold() for word in ("guard","embed","whisper","tts","moderation","ocr"))}))


def observer_live(root,now=None):
    now=time.time() if now is None else now
    try:
        last=read_json(root/"fcc-observer-heartbeat.json",1000)["time"]
        return type(last) in (float,int) and 0<=now-last<=45
    except (OSError,ValueError,TypeError,KeyError):
        return False


def schedule_next(root,scopes,now=None):
    """Reserve one allowance before any call. A crash does not refund it."""
    now=time.time() if now is None else now
    if not scopes or not observer_live(root,now):
        return None
    lock=root/"fcc-probe.lock"
    root.mkdir(exist_ok=True,parents=True)
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError:
        return None
    try:
        os.close(fd)
        path=root/"fcc-probe-state.json"
        try:
            state=read_json(path,2000)
            last=float(state["last_at"])
            last_scope=state.get("last_scope","")
            count=int(state["count"])
        except FileNotFoundError:
            last=0;last_scope="";count=0;state={}
        except (OSError,ValueError,TypeError,KeyError):
            return None
        # No reset on process restart; fail closed on invalid state.
        if now-last<INTERVAL:
            return None
        day=datetime.fromtimestamp(now,timezone.utc).date().isoformat()
        if state.get("day")!=day:
            count=0
        if not 0<=count<DAILY_LIMIT:
            return None
        scope=next((x for x in scopes if x>last_scope),scopes[0])
        atomic_json(path,{"day":day,"count":count+1,"last_at":now,"last_scope":scope})
        return scope
    finally:
        try: lock.unlink()
        except OSError: pass


def run_probe(port,scope):
    """One local FCC request; no keys, route edits, retries or response retention."""
    provider,sep,model=scope.partition("/")
    if not sep or provider not in TEXT_MODELS or not MODEL.fullmatch(model) or not TEXT_MODELS[provider].match(model):
        raise ValueError("Unsupported text route")
    if type(port) is not int or not 1<=port<=65535:
        raise ValueError("Invalid local FCC port")
    body=json.dumps({"model":scope,"messages":[{"role":"user","content":"Reply OK."}],"max_tokens":4,"stream":False}).encode()
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=25)
    try:
        conn.request("POST","/v1/chat/completions",body=body,headers={"Content-Type":"application/json"})
        response=conn.getresponse()
        # The provider response itself is not recorded here; the observer stores numeric headers only.
        response.read(4096)
        return response.status
    finally:
        conn.close()
