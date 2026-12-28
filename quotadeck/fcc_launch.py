"""Explicitly start FCC with passive quota monitoring, never replace its installation."""
import os
from pathlib import Path
import socket
import subprocess
import sys


def start_observed_fcc(port=8082):
    if os.name!="nt":
        raise RuntimeError("Observed FCC launch currently supports Windows uv installation only.")
    with socket.socket() as sock:
        sock.settimeout(0.35)
        if sock.connect_ex(("127.0.0.1",port))==0:
            raise RuntimeError("FCC port is already in use; close the existing server normally first.")
    uv=Path(os.environ.get("UV_TOOL_DIR") or Path(os.environ["APPDATA"])/"uv"/"tools")
    python=uv/"free-claude-code"/"Scripts"/"python.exe"
    if getattr(sys,"frozen",False):
        script=Path(sys.executable).parent/"observer"/"quotadeck"/"fcc_observer.py"
    else:
        script=Path(__file__).with_name("fcc_observer.py")
    if not python.is_file() or not script.is_file():
        raise RuntimeError("Existing FCC uv environment or observer files not found.")
    return subprocess.Popen([str(python),str(script)],stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
