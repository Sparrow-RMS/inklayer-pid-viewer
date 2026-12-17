# Tooltip gaps (item b part 2)

`inklayer-react` has no prop or hook for its own buttons (checked `dist/index.d.ts`), and we do not fork or edit it (SPEC rule 3). So these stay as the engine renders them.

## Native `title=` still rendered by the engine (Radix `rt-reset` buttons in its header/toolbar)
Select, Rectangle, Circle, Note, Arrow, Cloud, Free Hand, Free Highlight, Text, Signature, Stamp, "Show annotation authors · Hold Alt to peek". English text from the engine's locale file, so the reference copy (`tool.*` ids in `tooltipCopy.ts`) is not applied.
Also engine-side: the sidebar toggle and search buttons (`annotator:sidebar.toggle`, `viewer:search.search`).
`e2e/ui/nodes.spec.ts` still uses `getByTitle` for these (they are engine titles, not ours).

## Engine buttons without an accessible name (the 5 `withoutAccessibleName`)
Seen in the e2e mock at the viewer: 3 `rt-Button`/`rt-IconButton` size-1 and size-2 outline buttons with only an SVG icon (one has `data-state="closed"`, one is disabled). No title, no aria-label, and the engine gives no prop to set one.
Fix options for item c (pick one): (a) a small effect in `App.tsx` that sets `aria-label`/`data-tip` on the engine's buttons by their position or icon after mount (fragile across engine versions); (b) hide the engine's header and render our own toolbar/tools in the page header (already planned in plan-c, C3b). Not done here.

## Not changed on purpose
- `PdfAnnotator title={fileName}`, `ActionToast title=`, `<Dialog title=>`: component props, not tooltips.
- `Plant3DView.tsx` `<iframe title=...>`: the iframe's accessible name.

## Risk
Disabled buttons: `data-tip` with the "Viewers/Members can't do this" text sits on `disabled` controls. Safari/iPad does not fire pointer events on disabled form controls, so hover/press-hold may not show the card there. Native `title` had the same limit on touch. If it matters: wrap the disabled control in a span that carries `data-tip`, or `pointer-events: none` on the button with the tip on the wrapper (layout work, left for item c).
