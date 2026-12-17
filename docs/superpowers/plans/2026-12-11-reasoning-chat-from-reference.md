# Chat tab rebuilt from the reference design (2026-12-11)

Reference: `C:\Users\apoorav\Downloads\PID chat with zoom.html` (not committed: its sheet image is client content). Replay its demo before building.
Builds on `2026-12-11-thinking-and-zoom-bubbles.md` (events, routes, TraceEvents, all committed). Nothing is paid: every step is tested with the mock agent, the recorded HSD trace and a dry-run script.

## What the reference changes against what we have

| Reference | Today | Change |
|---|---|---|
| One card per agent turn: header (icon, "Reasoning", meta "Done · 16 steps · 16 zoom points"), timeline, footer | A thinking accordion plus separate zoom bubbles | One card. Zoom groups live **inside** the timeline where they happened; the separate bubbles go |
| Timeline in arrival order: short numbered rows, then a zoom group (label + one chip per zoom) | Steps and zooms are two lists | Merge into one ordered list of items (`step` or `zoomGroup`) |
| Running: open, latest step in the footer, Stop. Done: collapses, answer in the footer. Stopped: "Run stopped", steps and zooms kept | Accordion stays closed, summary "Worked for …" | Same states, from the status of the run |
| Chip = pressed toggle; same chip again or Esc returns to fit; label "id · 6.7×" with "Fit sheet" in the viewer | A zoom is a timed pulse: in, hold 2.5 s, out | Zoom is a **state** that stays until cleared. No timer. The timed pulse is removed |
| Follow: the viewer follows each new zoom live; any user zoom, pan or chip click stops following for that run | Live pulse, throttled | Follow flag per run |
| scale = min(W/(bw·1.25), H/(bh·1.25)), clamp [fit, max], centre; 450 ms ease-out; none under reduced motion; re-applied on resize | `zoomViewerTo` by synthetic wheel events, no animation | New viewport zoom on the pdf.js viewer (see S2) |
| Zoom point = id, label, page, bbox [x, y, w, h] in 0–1 | Event has `box` [x0, y0, x1, y1], `label`, no page | Event gets `page` and `bbox` as [x, y, w, h] (box kept until the viewer is moved over) |
| Composer pinned; aria-live log; aria-expanded header; aria-pressed chips; focus rings | Composer pinned already; no aria-live, no aria-pressed | Add |

Colours and type: our `--ds-*` tokens and IBM Plex (the reference palette is only a guide). Per-turn card = the reference's `.agent` look on `--ds-surface` tokens.

## Decisions (user, 2026-12-11: "go with your recommendations", 3 amended)

All six follow the recommendation below. **3 amended:** the cost line is shown while we test, and must be **removed before deployment** (ROADMAP 4.6).

1. **Step rows**: keep our nested "heading opens its full text" under each numbered row (recommended: it is what you asked for before) or plain short rows as in the reference.
2. **Stop button**: needs a server cancel (today a run only ends by finishing, failing or the client going away). Recommended: build `POST /agent/harness/runs/{id}/cancel` (admin only, kills the harness process, status `cancelled`, the trace and zooms are kept). Admin only because runs are admin only.
3. **Final answer text**: the footer shows the agent's last message (recommended) or our "Worked for 13m, $1.09" line plus the node count. Recommended: both, the answer first, the cost line small under it.
4. **Zoom zoom-out when the live run ends**: stay on the last zoom (reference) or fit the page when the run finishes. Recommended: fit the page when the run ends, unless you are following a zoom you clicked.
5. **Max zoom**: the reference uses 6× of fit. Real crops are 17–37% of the page, so 6× is enough; confirm.
6. **Multi-page**: a sheet is one PDF page today, so `page` is 0. We carry the field and switch pages if it ever differs (no new UI).

## Steps

S1 **Data contract (agent)**: zoom event gains `page` (0) and `bbox` [x, y, w, h]; every step and zoom event gets an `order` number so the card can interleave; `GET /trace` returns the same list, in order. Result event carries the agent's final message as `answer`. Tests with synthetic lines.
S2 **Viewport zoom (viewer, the risky one)**: `viewportZoom(bbox, page, opts)` on the pdf.js viewer: compute scale and centre as in the reference, animate scale and scroll together over 450 ms with `requestAnimationFrame` (no animation when `prefers-reduced-motion`), clamp to [fit, 6× fit]; switch page first when it differs; re-apply on resize; manual wheel, pan and pinch are left alone and clear **follow** only (the label stays until Esc or Fit sheet, as the reference's behaviour says "should not clear the label unexpectedly"). Label tag "id · 6.7×" + "Fit sheet" button over the viewer. Esc and re-click return to fit-page. Dry-run on the real HSD page (270°) with the recorded boxes: the target must fill the view and be centred, every one of the 35.
S3 **Chat card**: `ReasoningCard` replaces the thinking accordion and the zoom bubbles: header button with aria-expanded, status icon (dots, check, stop), meta with plural rules ("1 step · 1 zoom point"), the ordered timeline, footer (latest step + Stop while running, the answer when done, "Run stopped" when stopped), chips with aria-pressed and a visible focus ring, aria-live on the list. Auto-collapse on done; reopening shows every chip. One card per turn.
S4 **Follow + states**: follow on at run start, off on any chip click, wheel, pan, Fit sheet, Esc; live zoom events drive `viewportZoom` only while following. Stop button calls the cancel route; stopped card keeps steps and zooms.
S5 **Restore from history**: on reload or Recent, rebuild the card from `/trace` (the finished or stopped run) so every chip works. This also closes the earlier "reattach" gap for live runs.
S6 **Cancel route (if decision 2 = yes)**: `POST /agent/harness/runs/{id}/cancel`, admin only; test with the fake harness. The NDJSON stream ends with `{type:'cancelled', runId}` (not `error`); nothing is imported; a second cancel returns `{status}`.
S7 **Tests and dry run**: Playwright with the mock agent: arrival order, plurals, collapse and reopen, pressed state, Esc, Fit sheet, follow stops after a manual zoom, resize re-applies, stop keeps zooms, reload restores. A dry-run script plays all 35 real boxes on the real HSD page and asserts each fills the view. Then reviewer-opus on the diff.

## Locked and untouched
Dock layout, comment UI, PDF match flow, Q4 rules, roles. The viewer's own wheel and pan stay as they are. `ChatPanel.css` changes only for the chat card.

## Risks
- pdf.js scale on a 270° page: the dry run in S2 is the check.
- Animating a pdf.js viewer re-renders pages at the end of the move; a very large scale on a big sheet costs memory (cap at 6× fit).
- Esc is already used by other overlays; zoom reset must not fire while a menu or dialog is open (same guard the worksheet uses).
- Cancel kills the harness process: the partly written job must not appear as a finished run.
