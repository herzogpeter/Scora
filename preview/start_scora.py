"""First-run bootstrap for the packaged Scora browser preview. Uses only loopback."""

import argparse
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import venv
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".preview-venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PITCH = "basic-pitch==0.4.0"
MODEL = ROOT / ".data/models/htdemucs.onnx"
WEIGHTS = "https://huggingface.co/StemSplitio/htdemucs-onnx/resolve/d54ed9eb60e258ea82131c6ee14578628816456a/htdemucs_fp16weights.onnx"
CHECKSUM = "d05c269d0178d2a72ad484b10b11dd370193fc923201c3b27a99f848745db70a"


def storage():
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Scora First Listen Preview/Projects"
    if os.name == "nt":
        return (
            Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData/Local"))
            / "Scora First Listen Preview/Projects"
        )
    return (
        Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share"))
        / "scora-first-listen-preview/projects"
    )


def prepare():
    requirements = ROOT / "requirements.txt"
    fingerprint = hashlib.sha256(requirements.read_bytes() + PITCH.encode()).hexdigest()
    marker = ENV / "scora-installed"
    if PYTHON.exists() and marker.exists() and marker.read_text() == fingerprint:
        return
    print(
        "Installing Scora's Python dependencies in this folder. First launch needs internet.",
        flush=True,
    )
    uv = shutil.which("uv")
    if not PYTHON.exists():
        venv.EnvBuilder(with_pip=not uv).create(ENV)
    install = (
        [uv, "pip", "install", "--python", str(PYTHON)]
        if uv
        else [str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check"]
    )
    subprocess.run([*install, "-r", str(requirements)], check=True)
    subprocess.run([*install, "--no-deps", PITCH], check=True)
    subprocess.run(
        [
            str(PYTHON),
            "-c",
            "from server import main; from importlib.util import find_spec; assert find_spec('basic_pitch')",
        ],
        check=True,
    )
    marker.write_text(fingerprint)


def install_model():
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    if MODEL.exists():
        with MODEL.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == CHECKSUM:
                return
    print("Downloading optional voice separation weights (158 MiB)…", flush=True)
    with tempfile.TemporaryDirectory(dir=MODEL.parent) as tmp:
        candidate = Path(tmp) / "weights"
        with urllib.request.urlopen(WEIGHTS, timeout=60) as response, candidate.open("wb") as f:
            shutil.copyfileobj(response, f)
        with candidate.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != CHECKSUM:
                raise ValueError("The model checksum did not match.")
        candidate.replace(MODEL)


def serve(open_browser):
    import uvicorn

    os.environ.setdefault("SCORA_DATA", str(storage()))
    print("Project folder:", os.environ["SCORA_DATA"], flush=True)
    # Reserve the actual listening socket before sending the browser to it.
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", int(os.environ.get("SCORA_PORT", "8766"))))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/#ensembles"
        server = uvicorn.Server(uvicorn.Config("server.main:app", access_log=False))

        def ready():
            while not server.started and not server.should_exit:
                time.sleep(0.1)
            if server.started:
                print(
                    f"Scora is ready at {url}\nKeep this window open. Press Ctrl+C here to quit.",
                    flush=True,
                )
                if open_browser:
                    webbrowser.open(url)

        threading.Thread(target=ready, daemon=True).start()
        server.run(sockets=[sock])
        return 0 if server.started else 1


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demucs", action="store_true", help="Download optional separation weights")
    parser.add_argument("--no-browser", action="store_true", help="Print the URL without opening it")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        raise SystemExit("Scora needs Python 3.11 or newer. See START HERE.txt.")
    if not (ROOT / "dist/index.html").exists():
        raise SystemExit("Extract the complete Scora-Preview.zip package from GitHub Releases first.")
    if Path(sys.prefix).resolve() != ENV.resolve():
        prepare()
        command = [str(PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]]
        if os.name == "nt":
            return subprocess.call(command)
        os.execv(command[0], command)
    if args.demucs:
        try:
            install_model()
        except (ValueError, OSError) as error:
            print(f"Voice separation unavailable ({error}). Continuing with Basic Pitch.")
    return serve(not args.no_browser)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Setup failed ({exc}). Check your connection and Python installation, then retry.")
