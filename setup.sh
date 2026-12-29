#!/bin/bash
# Install local dependencies and repeatably build the desktop and browser clients.
set -euo pipefail
cd "$(dirname "$0")"
if command -v uv >/dev/null; then
    if [ ! -x .venv/bin/python ]; then uv venv --python 3.11; fi
    uv pip install --python .venv/bin/python -r requirements.txt pytest httpx2
    # Only the ONNX model file from this wheel is used. Do not install TensorFlow.
    uv pip install --python .venv/bin/python --no-deps basic-pitch==0.4.0
else
    if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
    .venv/bin/python -m pip install -r requirements.txt pytest httpx2
    .venv/bin/python -m pip install --no-deps basic-pitch==0.4.0
fi
mkdir -p .data/models
model=.data/models/htdemucs.onnx
if [ "${SCORA_NO_DEMUCS:-0}" != "1" ] && [ ! -s "$model" ]; then
    url="https://huggingface.co/StemSplitio/htdemucs-onnx/resolve/d54ed9eb60e258ea82131c6ee14578628816456a/htdemucs_fp16weights.onnx"
    if curl -fL --retry 2 "$url" -o "$model.part" && echo "d05c269d0178d2a72ad484b10b11dd370193fc923201c3b27a99f848745db70a  $model.part" | shasum -a 256 -c -; then
        mv "$model.part" "$model"
    else
        echo "Demucs unavailable. Basic Pitch can still transcribe the mix." >&2
    fi
fi
if [ "${SCORA_NO_PDF:-0}" != "1" ]; then
    ./desktop/install-lilypond.sh || echo "PDF preview unavailable. Install LilyPond to enable it." >&2
fi
npm ci
npm run build
if [[ "$(uname -s)" == "Darwin" ]] && xcrun -f swiftc >/dev/null 2>&1; then
    ./desktop/build.sh
    echo "Open Scora.app in this folder to start the studio."
fi
echo "Browser option: run npm start and visit http://127.0.0.1:8765"
