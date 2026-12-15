#!/bin/sh
# Reseeds a fresh organisation, runs every live spec, and writes .lavish/hand-test-results.json.
# Needs the local agent (:4092, PIPELINE_CONCURRENCY=1, AGENT_API_KEYS=shared-test-key) and viewer (:5193) running.
SP=${LIVE_SCRATCH:-C:/Users/apoorav/AppData/Local/Temp/claude/s/297405636974/scratchpad}
export LIVE_DATA_DIR=$SP/data SEED_JSON=$SP/seed.json PIPELINE_JOBS_DIR=$SP/data ANTHROPIC_API_KEY=invalid-test-key OPENAI_API_KEY=invalid-test-key
(cd agent && .venv/Scripts/python.exe ../e2e-live/seed.py "$LIVE_DATA_DIR" ../data/eval/dg010-general-fixes/jobs/drawing-d6b400884b94 "$SEED_JSON" >/dev/null) || exit 1
rm -rf .lavish/shots
npx playwright test -c playwright.live.config.ts "$@"
node e2e-live/report.mjs
node e2e-live/build-page.mjs
