# Viewer part 1, Part B: chat dock (pre-complete)

Pre-complete: built for hand-testing, not yet complete. No Playwright or e2e run, no new specs, nothing committed, no pipeline run. Checked with `tsc -b` and `vite build` (both pass) plus one browser smoke of `/dev-chat.html` (renders, no console errors, no sideways scroll, user bubble `rgb(221,243,229)` = #DDF3E5, radius 10/10/2/10, validation report has 5 `li` for 5 findings).

## Review page (dev only, sample data)
`npm run dev`, then open **http://localhost:5173/dev-chat.html** (the port Vite prints). Not in the production build (`dist/` has no dev-chat.html). Buttons jump to Chat / Questions empty / Questions row / Changes empty / Changes card / Changes card + manual form, and switch typing dots, status spinner, role (admin or viewer), dock width, collapsed state. All four Reasoning states sit on the left at dock width. Data is hand-written in `src/design/dev/chatSample.ts` and marked SAMPLE.

## Files
- Changed: `src/components/{ChatPanel.tsx,ChatPanel.css,ReviewSidebar.tsx,ReasoningCard.tsx,QuestionsTab.tsx,QuestionRow.tsx,ChangesTab.tsx,ChangeCard.tsx,ManualChangeForm.tsx,Pill.tsx}`, `src/design/{Accordion.tsx (iconNode),Composer.tsx (sendTip)}`.
- New: `src/components/ValidationReport.tsx`, `src/lib/validationReport.ts`, `dev-chat.html`, `src/design/dev/{ChatPage.tsx,chatMain.tsx,chatSample.ts}`.
- Not touched: drawing page, App.tsx, ViewerToolbar, viewportZoom, drawingFocus, data layer, API calls, `components/NodeChip.tsx` and `CardPill.tsx` (CardPill gets the new look through Pill).

## What changed
- B1 Tabs: shared `Tabs` (arrow keys, Home, End), counts on Questions and Changes, 60 px header (`--topbar-h`), collapse = icon button; collapsed = round icon button with Chat icon and a badge (open questions plus pending changes). Drawer behaviour below 1100 px is the shell's, unchanged.
- B2 Bubbles: user #DDF3E5 / #BFE3CB / #0B3D22, radius 10 10 2 10; assistant white, radius 10 10 10 2; long words wrap; typing dots, error, folded bubbles restyled; "Tip:" messages show as a quiet bubble with the bulb.
- B3 Reasoning card: shared `Accordion` card variant, 28 px tile (dots while running, check when done, square when stopped), numbered 20 px steps, zoom groups. Props unchanged (new optional `defaultOpen`). Streaming and fold-at-end unchanged.
- B4 Zoom tags: shared `Chip` (`aria-pressed`, still follows the real zoom store), tooltip = region name, "+N more" is a real button, `.reasoning-chip` class kept.
- B5 Node cards: node chip (colour from the node), title, page, description, mono stats, node sheet in an Accordion, Accept (`acc`), Reject, Undo, worksheet button with chevron. Accepted and rejected differ by tint, border style, icon and word.
- B6 Validation report: parsed only for display from the existing "Pipeline finished." text. One card, summary "Node-rule checks: N errors, N warnings", groups by page and severity (errors open), Copy button. Grouped by severity only (not by node): the lines have no reliable node field. Every `• [severity]` line becomes one `li` (checked on a sample: 4 lines in, 4 out; multi-line details are kept).
- B7 Composer: shared `Composer` (16 px, grows to about 4 lines, Enter sends, Shift+Enter newline), safe-area padding, `overscroll-behavior: contain` on the log. `interactive-widget=resizes-content` was already in `index.html`. A real iPad is needed to confirm the keyboard behaviour.
- B8 Questions and Changes: shared empty states, `QuestionRow` and `ChangeCard` use `sp-card`, `Button` and `Accordion`; the manual form uses the shared card and buttons.
- B9: dev page above.
- Placed by me (no place in v5): the validation card, the "needs review" badge on the worksheet button, the viewer/read-only notice, the Show-all button, the filter and form restyle (still the old `ds-` pieces, resized for touch).

## Numbers
- Distinct hex colours in `src/` outside tokens.css: 167 (168 at the end of Part A). In the chat files themselves: 1 (`#fff` on the collapsed button text).
- Native `title=` left on elements in the chat files: 0 (tooltips use `data-tip`).
- Targets under 44 px on touch: not measured (no audit run). By CSS every dock control gets 44 px under `pointer: coarse` (buttons, icon buttons, chips, tabs, filters, choices). On a mouse the same controls are 30 to 34 px by design.
- Fields under 16 px: none by CSS (chat composer and the dock fields are 16 px).

## Not done / known
- The node chip becomes a button only when `onShowNode` is passed; App.tsx does not pass it yet (the drawing agent wires it). Until then it is plain text.
- Worksheet button always reads "HAZOP worksheet (n)", not "Generate worksheet" when none exists: that button opens the worksheet dialog (Generate lives inside), and ~15 e2e tests click it by that name.
- Pressed zoom tags cannot be shown on the dev page (they follow the real drawing zoom). Seen on `/dev-components.html`.
- "Show on drawing" on the dev page's change card calls the real review API and shows its error.
- e2e selectors that will break (not run): `summary` locators for question rows and folded chat bubbles (now `button.sp-acc-head`), `.reasoning-head`, `#...No changes yet. Send answers...` text (now title "No pending changes" plus a hint), `.chat-edge-tab` text/shape, `.ds-card` / `.ds-disclosure` on question and change cards. Update them when you decide to run the suite.
- Not measured: `__sparrowTouchAudit`, `__sparrowAudit`, 820 x 1180 layout.

## Hand-test checklist
- [ ] /dev-chat.html opens with no console errors
- [ ] Chat: user bubble, assistant bubble, long unbroken text wraps (no sideways scroll), folded comment opens
- [ ] Reasoning: running (open, dots, Stop), done open and closed, stopped; chevron turns 90 degrees; Enter and Space toggle
- [ ] Zoom tags: tap calls the handler (readout on the page); "+N more" expands; tooltip shows the region
- [ ] Node cards: pending, accepted, rejected differ without colour; Accept/Reject/Undo change the sample; node sheet opens
- [ ] Validation report: counts, errors open, warnings and notes closed, Copy works
- [ ] Tip bubble, error bubble with Details, typing dots, status spinner, empty chat
- [ ] Composer: Enter sends, Shift+Enter adds a line, grows to about 4 lines, no iOS zoom on focus (iPad)
- [ ] Questions: empty and one row (open it, answer, Save); Changes: empty, one card, manual form
- [ ] Tabs: arrow keys, Home, End; counts; collapse and reopen (badge)
- [ ] iPad: all targets feel 44 px, keyboard does not hide the composer
