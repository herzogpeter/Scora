#!/bin/bash
# Install the pinned Apple Silicon build privately, without changing PATH.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -sm)" == "Darwin arm64" ]] || exit 0
[[ ! -x .data/lilypond/bin/lilypond ]] || exit 0
if command -v lilypond >/dev/null; then exit 0; fi
mkdir -p .data
scratch="$(mktemp -d)"
trap 'rm -r "$scratch"' EXIT
name=lilypond-2.26.0
url="https://gitlab.com/api/v4/projects/lilypond%2Flilypond/packages/generic/lilypond/2.26.0/$name-darwin-arm64.tar.gz"
curl -fsSL --retry 2 "$url" -o "$scratch/lily.tar.gz"
echo "18ffc454fef3753c26a015d95a3c232f89b22f052b897c046e0198740a1221be  $scratch/lily.tar.gz" | shasum -a 256 -c -
tar -xzf "$scratch/lily.tar.gz" -C "$scratch"
mkdir -p .data/lilypond
rsync -a "$scratch/$name/" .data/lilypond/
