#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Finder launches must not depend on reading the source tree in Documents.
support="$HOME/Library/Application Support/Scora"
runtime="$support/Runtime"
mkdir -p "$runtime"/{server,dist,.data/models} "$support/Projects"
# App-owned build artifacts only. Never sync over the Projects directory.
rsync -a --delete --exclude='__pycache__' server/ "$runtime/server/"
rsync -a --delete dist/ "$runtime/dist/"
rsync -a --delete --exclude='__pycache__' .venv/ "$runtime/.venv/"
if [ -f .data/models/htdemucs.onnx ]; then
    rsync -a .data/models/htdemucs.onnx "$runtime/.data/models/"
fi
if [ -x .data/lilypond/bin/lilypond ]; then
    mkdir -p "$runtime/.data/lilypond"
    rsync -a --delete .data/lilypond/ "$runtime/.data/lilypond/"
fi
bundle="Scora.app/Contents"
mkdir -p "$bundle/MacOS" "$bundle/Resources"
cp desktop/Info.plist "$bundle/"
cp desktop/Scora.icns "$bundle/Resources/"
swiftc -O -parse-as-library desktop/Scora.swift -o "$bundle/MacOS/Scora"
codesign --force -s - Scora.app
