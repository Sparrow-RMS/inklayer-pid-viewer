# Viewer baseline (pre-complete)

A1 skipped on the user's instruction: no Playwright or e2e run, no screenshot or audit capture. Checks for Part A: `tsc -b` and `vite build` (both pass), plus the dev page `/dev-components.html` measured once with `__sparrowTouchAudit` (WebKit, touch emulation, 1180x820 and 820x1180): 0 targets under 44 px, 0 fields under 16 px, no console errors.
Last known e2e state (revamp-notes/REPORT.md): 120 of 134 passed; plant3d.spec.ts:47 and harnessThinking.spec.ts:588 undiagnosed. Part A changes colours, fonts and shared pieces only, and was not run against the suite.
Distinct hex colours in src/ outside tokens.css: 218 (earlier baseline), 225 at the start of Part A, 168 now.
