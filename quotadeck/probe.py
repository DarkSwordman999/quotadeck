"""Explicit user-triggered bounded tests; never a source of invented quotas."""
from datetime import datetime, timezone
import http.client
import hashlib
import json
import os
import re
import time

from .storage import atomic_json, read_json
from .telemetry import MODEL

PROVIDERS=("groq","mistral","sambanova")
DAILY_LIMIT=6
TEXT_MODELS={
    "groq": re.compile(r"(?:allam-|openai/gpt-oss-(?:20b|120b)$|qwen/qwen|llama-|meta-llama/llama-[^/]+(?:instruct|versatile))",re.I),
    "mistral":re.compile(r"(?:mistral-(?:small|medium|large)(?:-|$)|ministral-|magistral-|devstral-)",re.I),
    "sambanova":re.compile(r"(?:GLM-|MiniMax-|gemma-|gpt-oss-|DeepSeek-|Meta-Llama-|Qwen)",re.I),
}


def eligible_scopes(snapshot,provider):
    if provider=="all":
        return tuple(sorted({scope for name in PROVIDERS for scope in eligible_scopes(snapshot,name)}))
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


def record_probe_status(root,scope,status):
    # Request status is not quota, and must never be shown as availability.
    key=hashlib.sha256(scope.encode()).hexdigest()[:32]
    atomic_json(root/"fcc-probe-results"/(key+".json"),
                {"scope":scope,"status":status,"at":time.time()})


def probe_results(root):
    results={}
    now=time.time()
    for path in sorted((root/"fcc-probe-results").glob("*.json"))[:1000]:
        try:
            if path.is_symlink(): continue
            data=read_json(path,1000)
            scope,status,at=data["scope"],data["status"],data["at"]
            provider,sep,model=scope.partition("/")
            if (sep and provider in PROVIDERS and MODEL.fullmatch(model)
                and type(status) is int and 0<=status<=599
                and type(at) in (float,int) and now-86400<=at<=now+1
                and path.stem==hashlib.sha256(scope.encode()).hexdigest()[:32]):
                results[scope]=(status,at)
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
    return results


def reserve_manual_batch(root,scopes,max_per_click=3,now=None):
    """Only invoked after a user's click and confirmation. Reserve before traffic."""
    now=time.time() if now is None else now
    if not scopes or not observer_live(root,now):return ()
    selected={}
    for scope in sorted(set(scopes)):
        provider,sep,model=scope.partition("/")
        if sep and provider in PROVIDERS and MODEL.fullmatch(model) and TEXT_MODELS[provider].match(model):
            selected.setdefault(provider,[]).append(scope)
    if not selected:return ()
    root.mkdir(exist_ok=True,parents=True)
    lock=root/"fcc-probe.lock"
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError:
        return ()
    try:
        os.close(fd)
        path=root/"fcc-manual-budget.json"
        try:
            state=read_json(path,4000);last=float(state["last_at"]);count=int(state["count"])
            cursors=state["cursors"]
            if not isinstance(cursors,dict):return ()
        except FileNotFoundError:
            state={};last=0;count=0;cursors={}
        except (OSError,ValueError,TypeError,KeyError):
            return ()
        if now-last<5:return ()
        day=datetime.fromtimestamp(now,timezone.utc).date().isoformat()
        if state.get("day")!=day:count=0
        if not 0<=count<DAILY_LIMIT:return ()
        chosen=[]
        for provider,options in sorted(selected.items()):
            previous=cursors.get(provider,"")
            scope=next((x for x in options if x>previous),options[0])
            chosen.append(scope);cursors[provider]=scope
            if len(chosen)>=min(max_per_click,DAILY_LIMIT-count):break
        atomic_json(path,{"day":day,"count":count+len(chosen),"last_at":now,"cursors":cursors})
        return tuple(chosen)
    finally:
        try:lock.unlink()
        except OSError:pass
