"""Render only the application's own generated notation in a private scratch directory."""

import os
import shutil
import subprocess
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from .exports import lilypond

ROOT = Path(__file__).resolve().parents[1]
printer = threading.BoundedSemaphore(1)


class PreviewError(Exception):
    pass


def binary():
    for path in (
        ROOT / ".data/lilypond/bin/lilypond",
        Path("/opt/homebrew/bin/lilypond"),
        Path("/usr/local/bin/lilypond"),
        Path("/Applications/LilyPond.app/Contents/Resources/bin/lilypond"),
    ):
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return shutil.which("lilypond")


def pdf(project):
    exe = binary()
    if not exe:
        raise PreviewError(
            "Install LilyPond to preview a PDF. LilyPond source and MusicXML exports remain available."
        )
    if not printer.acquire(blocking=False):
        raise PreviewError("A preview is already rendering. Please retry shortly.")
    try:
        with TemporaryDirectory(prefix="scora-print-") as work:
            folder = Path(work)
            (folder / "score.ly").write_bytes(lilypond(project))
            subprocess.run(
                [exe, "--pdf", "-dno-point-and-click", "-o", "score", "score.ly"],
                check=True,
                timeout=120,
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            data = (folder / "score.pdf").read_bytes()
            if not data.startswith(b"%PDF-"):
                raise PreviewError("No PDF was produced. Check the score layout.")
            return data
    except subprocess.TimeoutExpired:
        raise PreviewError(
            "PDF rendering timed out. Try a shorter section or export the source."
        ) from None
    except (OSError, subprocess.CalledProcessError):
        raise PreviewError(
            "LilyPond could not print this score. Check the layout or export the source."
        ) from None
    finally:
        printer.release()
