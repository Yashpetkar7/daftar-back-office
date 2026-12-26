"""Start Daftar with one command, on Windows, macOS or Linux.

    py scripts\\start.py            (Windows)        python3 scripts/start.py   (macOS, Linux)
    start.cmd                       (Windows, double-click or from PowerShell)

What it does, in order, and only what is missing:
  1. checks Python 3.11+ and Node 20+
  2. makes a virtual environment in .venv and installs requirements.txt (free, open-source packages)
  3. generates the synthetic data if data/generated is empty
  4. installs the web packages if web/node_modules is missing
  5. starts the API on http://localhost:8000 and the web app on http://localhost:3000, opens the browser,
     and stops both when you press Ctrl+C

Other commands:  test (all tests)  eval (dev scorecard)  data (regenerate data)  check (only steps 1-4)
No keys, no accounts and no local model are used. The stand-in model runs inside the API.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND, WEB = ROOT / "backend", ROOT / "web"
VENV = ROOT / ".venv"
WIN = os.name == "nt"
VPY = VENV / ("Scripts/python.exe" if WIN else "bin/python")
NPM = "npm.cmd" if WIN else "npm"


def say(msg: str) -> None:
    print(f"[daftar] {msg}", flush=True)


def need(cond: bool, msg: str) -> None:
    if not cond:
        say("STOP: " + msg)
        sys.exit(1)


def run(cmd: list, cwd: Path = ROOT, **kw) -> None:
    say(" ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True, **kw)


def check_tools() -> None:
    need(sys.version_info >= (3, 11), f"Python 3.11 or newer is needed (this is {sys.version.split()[0]}). "
                                      "Get it free from python.org.")
    node = shutil.which("node")
    need(node is not None, "Node.js 20 or newer is needed for the web app. Get the LTS version free from nodejs.org.")
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    need(int(out.lstrip("v").split(".")[0]) >= 20, f"Node.js 20 or newer is needed (this is {out}).")


def python_env() -> None:
    if not VPY.exists():
        say("making a virtual environment in .venv")
        venv.create(VENV, with_pip=True)
    stamp = VENV / ".requirements"
    req = (ROOT / "requirements.txt").read_text()
    if not stamp.exists() or stamp.read_text() != req:
        run([VPY, "-m", "pip", "install", "-q", "-r", ROOT / "requirements.txt"])
        stamp.write_text(req)


def data() -> None:
    g = ROOT / "data" / "generated"
    if not (g / "master.json").exists() or not (g / "freight_forwarder" / "master.json").exists():
        say("generating the synthetic data (a minute or two, once)")
        run([VPY, "-m", "daftar.gen"], cwd=BACKEND)


def web_env() -> None:
    if not (WEB / "node_modules").exists():
        run([NPM, "ci" if (WEB / "package-lock.json").exists() else "install"], cwd=WEB)


def wait_for(url: str, seconds: int = 120) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except Exception:
            time.sleep(1)
    return False


def _stop_on_term(*_):
    raise KeyboardInterrupt


def start(open_browser: bool = True) -> int:
    import signal
    signal.signal(signal.SIGTERM, _stop_on_term)  # a closed window or task kill stops both servers too
    env = {**os.environ, "DAFTAR_MODEL_BACKEND": os.environ.get("DAFTAR_MODEL_BACKEND", "mock"),
           "NEXT_PUBLIC_API_URL": os.environ.get("NEXT_PUBLIC_API_URL", "http://localhost:8000")}
    api = subprocess.Popen([str(VPY), "-m", "uvicorn", "daftar.api.app:app", "--port", "8000"], cwd=BACKEND, env=env)
    web = subprocess.Popen([NPM, "run", "dev"], cwd=WEB, env=env)
    try:
        ok_api = wait_for("http://localhost:8000/api/health")
        ok_web = wait_for("http://localhost:3000")
        say(f"API {'ready' if ok_api else 'NOT answering'} at http://localhost:8000 · "
            f"web {'ready' if ok_web else 'NOT answering'} at http://localhost:3000 · Ctrl+C stops both")
        if ok_web and open_browser:
            webbrowser.open("http://localhost:3000")
        while api.poll() is None and web.poll() is None:
            time.sleep(1)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for p in (web, api):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
        say("stopped")


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "start"
    check_tools()
    python_env()
    if cmd == "data":
        run([VPY, "-m", "daftar.gen"], cwd=BACKEND)
        return 0
    data()
    if cmd == "test":
        return subprocess.call([str(VPY), "-m", "pytest", "-q", "tests"], cwd=BACKEND)
    if cmd == "eval":
        return subprocess.call([str(VPY), "-m", "daftar.evals.run", "--split", "dev"], cwd=BACKEND)
    web_env()
    if cmd == "check":
        say("everything is installed")
        return 0
    if cmd == "start":
        return start(open_browser="--no-browser" not in argv)
    say(f"unknown command {cmd!r}: use start, test, eval, data or check")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
