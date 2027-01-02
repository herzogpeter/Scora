"""Build a shareable ZIP only from allowlisted files after npm ci and npm run build."""

import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREVIEW = ROOT / "preview"
OUT = ROOT / "releases/Scora-Preview.zip"


def package():
    files = {
        name: PREVIEW / name
        for name in ("start_scora.py", "Start Scora.cmd", "Start Scora.command", "START HERE.txt")
    }
    for name in (
        "requirements.txt",
        "server/ensemble-v1.npz",
        "server/instrument-v1.npz",
        "dist/index.html",
        "dist/scora.svg",
    ):
        files[name] = ROOT / name
    for path in [*(ROOT / "server").glob("*.py"), *(ROOT / "dist/assets").glob("*")]:
        if path.suffix in {".py", ".js", ".css", ".woff", ".woff2"}:
            files[path.relative_to(ROOT).as_posix()] = path
    for module in [*json.loads((ROOT / "package.json").read_text())["dependencies"], "scheduler"]:
        files["licenses/" + module.replace("/", "-") + ".txt"] = (
            ROOT / "node_modules" / module / "LICENSE"
        )
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(f"Unexpected linked file {name}")
            data = path.read_bytes()
            if name.endswith(".cmd"):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            item = zipfile.ZipInfo("Scora First Listen Preview/" + name, (2026, 12, 28, 0, 0, 0))
            item.create_system = 3
            item.external_attr = (0o100755 if name.endswith(".command") else 0o100644) << 16
            archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    OUT.with_suffix(".zip.sha256").write_text(f"{digest}  {OUT.name}\n")
    print(f"{OUT} · {len(files)} files · {digest}")


if __name__ == "__main__":
    package()
