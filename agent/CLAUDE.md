# hazop-agent: Python agent server

## Commands (run in `agent/`)
- Environment: `uv sync`. Add deps with `uv add <pkg>` (dev: `uv add --dev <pkg>`); never pip install into the project.
- Run: `uv run hazop-agent serve` (http://127.0.0.1:4002). Restart it after any Python change: it keeps the code it started with.
- Tests: one file `uv run pytest tests/test_x.py -q`; all `uv run pytest -q`
- Pipeline command line: see agent/README.md.

## Architecture
- Python >= 3.12, src layout: `src/hazop_agent/` (FastAPI `server.py`, LangGraph `graph/`, pipeline steps in `pipeline/`, `worksheets.py`, `study_package.py`, `chat.py`, `cli.py`).
- The pipeline is a port of `server/src/pipeline`; `tests/test_parity_js.py` checks it against the JS version.
- Storage: one folder per drawing under `data/jobs/` (override with `PIPELINE_JOBS_DIR`), plus `hazop.sqlite3` (worksheets, study package) and `chat.sqlite3` (chat threads).
- Settings come from `agent/.env` (see `.env.example`); the OpenAI key is `OPENAI_API_KEY`.

## Testing
- pytest with `asyncio_mode = "auto"`; shared fixtures in `tests/conftest.py`, data in `tests/fixtures/`.
- Tests are named `test_<module>.py` or by pipeline step (`test_step3_cluster.py`). A bug fix starts with a failing test that reproduces it.
- Slow tests (over 10 s, marked `@pytest.mark.slow`) are excluded by default; run them with `pytest -m slow`.

## Git
- Don't commit or push unless asked.
