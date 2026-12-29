#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export SCORA_PORT="$(.venv/bin/python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
export SCORA_DATA="$(mktemp -d)"
export URL="http://127.0.0.1:$SCORA_PORT"
export TEST_AUDIO="$SCORA_DATA/study/audio.wav"
.venv/bin/python -m server > "$SCORA_DATA/engine.log" 2>&1 &
pid=$!
clean_test_engine(){
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    if [[ -d "$SCORA_DATA" ]]; then rm -r "$SCORA_DATA"; fi
}
trap clean_test_engine EXIT
for i in {1..120}; do
    if ! kill -0 "$pid" 2>/dev/null; then cat "$SCORA_DATA/engine.log"; exit 1; fi
    if grep -q "Uvicorn running on" "$SCORA_DATA/engine.log" && [ -s "$TEST_AUDIO" ]; then break; fi
    sleep .5
done
if [ ! -f .data/models/htdemucs.onnx ]; then unset TEST_AUDIO; fi
node tests/workflow.mjs
node tests/sync.mjs
node tests/ultra.mjs
node tests/structural.mjs
node tests/assignment.mjs
node tests/timing.mjs
node tests/chart.mjs
node tests/expression.mjs
node tests/continuo.mjs
node tests/review_range.mjs
node tests/region.mjs
node tests/report.mjs
node tests/editorial.mjs
node tests/accuracy.mjs
node tests/reference.mjs
node tests/rhythm.mjs
node tests/lyrics.mjs
node tests/print.mjs
node tests/ensembles.mjs
node tests/sound.mjs
node tests/samples.mjs
node tests/sections.mjs
node tests/clocks.mjs
node tests/instruments.mjs
node tests/desks.mjs
node tests/sections_audio.mjs
node tests/phrase_assist.mjs
node tests/score_guide.mjs
