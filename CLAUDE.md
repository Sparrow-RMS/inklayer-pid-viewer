# InkLayer P&ID Viewer

P&ID review app for HAZOP studies: a React viewer plus a Python agent server that splits a drawing into HAZOP nodes and drafts worksheets.

## Roadmap
- Phases and progress: `docs/ROADMAP.md`. It is the one status file: update it when a phase or item changes.

## Layout
- `src/`: React 19 + Vite + TypeScript viewer, built on `inklayer-react`, `konva`, `pdfjs-dist`. Commands below.
- `agent/`: Python agent server (FastAPI + LangGraph). See agent/CLAUDE.md.
- `server/`: the original JS pipeline, kept for reference only. Nothing runs it; don't change it unless asked. The Python port in `agent/` is the live code.
- `data/`: created at runtime (drawings, results, worksheets, chats). Not in git, and it holds the team's work: never delete or rewrite it.

## Frontend commands (repo root)
- Install: `npm install` (npm, since the repo uses package-lock.json)
- Dev server: `npm run dev` (http://localhost:5173). Vite forwards `/agent/*` to the agent server on http://127.0.0.1:4002.
- Typecheck and build: `npm run build` (`tsc -b && vite build`)
- Lint: `npm run lint` (oxlint)
- There are no frontend unit tests yet.

## Cross-cutting rules
- New environment variables go in `agent/.env.example`. Never read or edit `agent/.env`.
- `agent/src/hazop_agent/docs/hazop_samples/` holds client HAZOP reports and is git-ignored. Don't copy their content into code, tests or commits.
- Only run checks for the part you touched.
- Don't commit or push unless asked.

## Explaining drawings and test results
- Whenever you explain a drawing, a node, a worksheet finding or a test/quality result, show images of the drawing: crops rendered from the PDF with the items in question boxed and labelled. Text alone is not enough.
- Each crop names its sheet and region, and each box says which tag, node or finding it marks.
- Quality checks compare against the hand-checked answer keys in `data/eval/<sheet>/` when one exists, and say which results are scored against the key and which are judgement.
- Render crops with the pipeline's own renderer (`hazop_agent.pipeline.pdf.render_region`) so page fractions and rotation match the pipeline's coordinates.

## When compacting
Keep the list of modified files, the commands used to verify them with their latest results, and decisions made about the approach.
