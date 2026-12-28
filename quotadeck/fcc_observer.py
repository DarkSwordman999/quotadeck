"""Run FCC normally with an opt-in, provider-scoped numeric header observer."""
import asyncio
import importlib
import json
from pathlib import Path
import sys
import time

# Executed by the existing FCC interpreter, without installing anything into it.
if __package__ in (None, ""):
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))

from quotadeck.storage import data_dir
from quotadeck.telemetry import HOSTS, MODEL, save_observation


def record_response(request,response,root):
    url=request.url
    provider=HOSTS.get(url.host)
    if (not provider or url.scheme!="https" or url.port not in (None,443)
        or request.method!="POST" or not url.path.endswith("/chat/completions")
        or not (200<=response.status_code<300 or response.status_code==429)):
        return False
    # Ignore all fields but the model ID; no auth, prompt, or response data is read or saved.
    if response.request.url != url:
        return False
    raw=request.content
    if not isinstance(raw,bytes) or len(raw)>4_000_000:
        return False
    body=json.loads(raw)
    model=body.get("model") if isinstance(body,dict) else None
    if not isinstance(model,str) or not MODEL.fullmatch(model):
        return False
    return save_observation(root,provider,model,response.headers,time.time())


def install_observer(client_class,root):
    original=client_class.send
    if getattr(original,"_quotadeck_observer",False):
        return
    async def send(self,request,*args,**kwargs):
        response=await original(self,request,*args,**kwargs)
        try:
            await asyncio.to_thread(record_response,request,response,root)
        except Exception:
            # Observer failure must never affect inference or disclose request content.
            pass
        return response
    send._quotadeck_observer=True
    client_class.send=send


def main():
    root=data_dir()
    patched=0
    for name in ("httpx2","httpx"):
        try:
            module=importlib.import_module(name)
        except ImportError:
            continue
        install_observer(module.AsyncClient,root)
        patched+=1
    if not patched:
        raise SystemExit("FCC HTTP transport is not supported")
    from free_claude_code.cli.entrypoints import serve
    serve(["--auto-started"])


if __name__=="__main__":
    main()
