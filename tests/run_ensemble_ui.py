"""Run one Ensemble browser test with throwaway projects and a private loopback port.

From the product worktree run python -B tests/run_ensemble_ui.py clocks --site <local UI build>.
Never installs software, builds an app, opens a user's project or starts a persistent service.
"""

import argparse
import asyncio
import os
import socket
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def create_fixture(projects, count=1):
    """Provide original test bars, with no study or library input."""
    import numpy as np

    from server import audio
    from server.music import Bar, Note, Project

    if audio.DATA.resolve() != projects.resolve() or projects.exists():
        raise RuntimeError("An unused temporary project directory is required.")
    bar = Bar(parts=[[Note(p=p, d=16)] for p in ("A4", "E4", "C4", "A2")])
    project = Project(
        id="study",
        title="Local test bar",
        key="A minor",
        meter="4/4",
        bpm=120,
        tuning=440,
        starts=[i * 2 for i in range(count + 1)],
        duration=count * 2,
        bars=[bar] * count,
    )
    folder = projects / project.id
    folder.mkdir(parents=True)
    (folder / "project.json").write_text(project.model_dump_json())
    signal = np.zeros(count * 2 * audio.SR, dtype=np.float32)
    audio.save_wav(folder / "audio.wav", signal)
    audio.spectrogram(folder, signal, project.tuning)


def test_app(site, projects, count=1):
    """Use the studio routes, with external review disabled in this process."""
    from fastapi.staticfiles import StaticFiles

    from server import audio, codex
    from server.main import app

    create_fixture(projects, count)

    def offline():
        raise codex.ReviewError("Live Codex is disabled in this test.")

    codex.executable = offline
    blocked = {"/api/ensemble/review", "/api/ensemble/phrases", "/api/ultra/review"}
    app.router.routes[:] = [
        r
        for r in app.routes
        if getattr(r, "name", None) != "ui" and getattr(r, "path", None) not in blocked
    ]
    app.mount("/", StaticFiles(directory=site, html=True), name="test-ui")

    @lru_cache(maxsize=2)
    def serial_decoder(path):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])

    audio.onnx = serial_decoder
    return app


async def check(args, projects):
    import uvicorn

    app = test_app(args.site, projects, 8 if args.case in ("phrase_assist", "corrections") else 1)
    if args.case in ("astra", "first_listen"):
        from test_astra import Provider, draft, tone

        from server import codex

        previewed = asyncio.Event()

        # Make the independent release-focused reading differ from the initial score.
        async def shorter(thread, data):
            if args.case == "first_listen" and data["phase"] == "revise":
                # Exercise actual polling and in-progress playback, even on a fast machine.
                await asyncio.wait_for(previewed.wait(), timeout=15)
            if data.get("focus") == "releases":
                import json

                return json.dumps(draft(notes=[tone(end=0.625)]))

        fake = Provider(projects.parent)
        fake.fail = shorter
        codex.connection = fake.connect

        @app.middleware("http")
        async def mark_fake(request, call_next):
            response = await call_next(request)
            if "/transcriptions/" in request.url.path and request.url.path.endswith("/draft"):
                previewed.set()
            response.headers["x-scora-test-provider"] = "fake"
            return response

    config = uvicorn.Config(app, lifespan="off", log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Test server failed to start")
                    await asyncio.sleep(0.02)
            cmd = ["node", str(ROOT / "tests" / (args.case + ".mjs"))]
            # Keep temporary browser socket paths short enough for macOS.
            env = dict(os.environ, URL=f"http://127.0.0.1:{port}", TMPDIR=str(ROOT / ".data"))
            process = await asyncio.create_subprocess_exec(*cmd, cwd=ROOT, env=env)
            try:
                async with asyncio.timeout(150):
                    return await process.wait()
            finally:
                if process.returncode is None:
                    process.terminate()
                    await process.wait()
        finally:
            server.should_exit = True
            await task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "case",
        choices=[
            "clocks",
            "samples",
            "sections_audio",
            "astra",
            "first_listen",
            "phrase_assist",
            "corrections",
        ],
    )
    parser.add_argument("--site", type=Path, required=True)
    args = parser.parse_args()
    args.site = args.site.resolve()
    if (
        not args.site.is_relative_to(ROOT)
        or not (args.site / "index.html").is_file()
        or args.site == ROOT
    ):
        parser.error("Select a separate local UI build inside this worktree.")
    sys.path.insert(0, str(ROOT))
    scratch = ROOT / ".data" / "checks"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="studio-") as tmp:
        projects = Path(tmp) / "projects"
        os.environ.update(SCORA_DATA=str(projects), TMPDIR=tmp, PYTHONDONTWRITEBYTECODE="1")
        tempfile.tempdir = tmp
        return asyncio.run(check(args, projects))


if __name__ == "__main__":
    sys.exit(main())
