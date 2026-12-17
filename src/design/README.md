# Design system: "drawing-office"

Warm paper, ink text, one accent. Dense, calm, built for process engineers doing repeated review work.
Dials: DENSITY high · MOTION near zero (120ms colour change only) · VARIANCE low.

- **Tokens:** `tokens.css` is the single source (Sparrow v5 green: brand, ink, status, node colours, radii, shadows, control heights, type). The older `--ds-*`, `--bots-*`, `--p3d-*`, `--p3n-*`, `--run-*` and Portal shell variables point at it. Light only: `<html data-theme="light">`; the dark blocks are kept but unused.
- **Shared v5 pieces (pre-complete):** `ui.css` + `index.ts` export `Button` `SplitButton` `IconButton` `Chip` `NodeChip` `Pill` `NeedChip` `Card` `EmptyState` `Tabs` `Accordion` `Composer` `Icon` (classes `sp-*`). Review page: `npm run dev`, open `/dev-components.html` (dev only, not in the build). Fonts: Poppins, Inter, JetBrains Mono.
- **Components:** `components.css`, every class prefixed `ds-`.
- **Icons:** `icons.svg` sprite (stroke, 16px).
- **Living style guide:** `.lavish/design-system/index.html` (shows every component, light and dark). It holds copies of these CSS files: refresh them after a change.
- **Rules and reasons:** the `pid-dashboard-taste` skill (`~/.claude/skills/pid-dashboard-taste/`). Palette and contrast ratios: its `references/tokens.md`. Run its pre-flight checklist before finishing any screen.

## Use it
```tsx
import '../design/tokens.css'
import '../design/components.css'
```
Wrap a sidebar in `.ds-sidebar`. The Chat tab (`ChatPanel.css`) uses the shared tokens, node chips and status pills.

## Components
| Class | Use |
|---|---|
| `ds-tabs` `ds-tab` `ds-count` | Tab bar (`role="tablist"`, `aria-selected`). Counts in mono. |
| `ds-panel` | Scrolling body of a tab. White in light mode. |
| `ds-bar` | Send bar, message bar. Paper colour. Say what happens next. |
| `ds-btn` (`--primary`, `--text`) | Enabled primary is filled; the same button disabled is flat. |
| `ds-link` | Text link that is a real `<button>`. |
| `ds-pill` (`--pending --rejected --accepted --neutral --selected`) | One per item, always icon + word. |
| `ds-seg` | Filter buttons with `aria-pressed` and counts. |
| `ds-group` | Hairline section, grouped by question. Heading is a `ds-link` to the question. |
| `ds-card` (`--quiet`), `ds-card-top`, `ds-headline`, `ds-where`, `ds-why` | The one card level. Plain sentence first. |
| `ds-change`, `ds-was`, `ds-now` | Before / after in words. |
| `ds-callout` | A check, shown once on the card it belongs to. |
| `ds-disclosure`, `ds-thread`, `ds-turn`, `ds-who`, `ds-jumps` `ds-jump` | A question: your answer, agent reply, links to its changes. |
| `ds-field`, `ds-savebar`, `ds-choice` | Answer box with its own Save, radio rows (40px). |
| `ds-action-note`, `ds-empty` | What chat did (with Undo), empty states. |
| `ds-icon` | Inline stroke icon (`components/Icon.tsx`, shapes also in `icons.svg`). |
| `ds-appbar` `ds-appbar-file` `ds-appbar-name` `ds-appbar-group` `ds-split` | Top bar: file (truncates) left, actions right; `ds-split` joins Run and its arrow. Height token `--ds-appbar-height`. |
| `ds-popover-anchor` `ds-popover` (`--left --right`) | Panel under its button (`components/Popover.tsx` handles Esc, outside click, focus return). |
| `ds-menu` `ds-menu-group` `ds-more` | Menu: item buttons, hairline `hr`, group label. `ds-more` styles a `<details>` summary ("Advanced"). |
| `ds-dock` `ds-dock-sep` | Drawing tools at the bottom-left of the drawing. The Nodes button uses `aria-pressed` and toggles the drawn node marks. |
| `ds-node-chip` | N-label with the node colour in `--c`. Colour only pairs it; the label is the cue. |
| `ds-strip` `ds-strip-label` `ds-chipbtn` | "Needs attention" row of filter chips (`aria-pressed`) above a table. |
| `ds-table-wrap` `ds-table` `ds-sticky` `ds-group-row` `ds-gw` | Sticky header and first column, group row for the parameter, guide-word tag. The wrap scrolls, the page does not. |
| `ds-rail` (`--stacked`) `ds-rail-head` `ds-rail-open` `ds-notice` | The review sidebar (`components/ReviewSidebar.tsx`): fixed to the right edge, stacked under the drawing at phone width. Head holds the tabs and a collapse button; `ds-notice` is the banner (node filter, selection). |
| `ds-gtitle` `ds-group-head` `ds-check` | Group title in a tab, the heading row of a change group, a 40px checkbox row ("Check with others"). |
| `ds-toast` | Bottom-left message with an Undo button. |
| `ds-action-toast` `ds-action-toast-bar` | Top-right card with one button (`ActionToast.tsx`): 10 s bar (hover or focus pauses), green and inactive once clicked, grey and inactive on timeout, then swipes away. `role="status"`, `data-state` open / accepted / expired. |
| `ds-spinner` (`--md`) | `Spinner.tsx`: ring plus label, `role="status"`, static dot under reduced motion. Use it, or the words "Loading…" / "Checking…", for every loading state. |
| `ds-ws` `ds-ws-*` | The worksheet (`components/HazopWorksheet.tsx`, pieces in `components/worksheet/`) fills the drawing area and keeps the drawing mounted. Its header, action bar, proposals panel and grid use the shared worksheet styles (`ds-ws-top`, `ds-ws-meta`, `ds-ws-no`, `ds-ws-select`, `ds-ws-text`, `ds-ws-item`, `ds-ws-kebab`). |

## Rules that bite
- Text in plain sentences. Never raw JSON or codes (`[V2-unassigned]`).
- Colour is never the only signal. Saturated colour only for status that needs attention.
- Sizes only 12 / 13 / 14 / 17. Spacing only 4 / 8 / 12 / 16 / 24.
- At most one card level. No left-border cards, gradients, emoji icons or decorative motion.
- Targets 40px. Undo beats a confirm dialog. Every control: default, hover, focus-visible, disabled.
- No cost estimate in the sidebar (it goes to the log on send). Never repeat a warning on every card.
- "I don't know" and unsaved drafts are never sent.
- Every loading state and every transition step shows a `Spinner` or the words "Loading…" (or a more specific "Checking…"). Never a silent wait or a bare disabled button.

## Not covered yet
Drawing overlay colours (before/after on the PDF), run/inspector view (R2.1 to R2.5), dark mode check on a real screen.
