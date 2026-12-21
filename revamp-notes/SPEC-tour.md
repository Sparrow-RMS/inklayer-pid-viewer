# Help tour specification

Main device: iPad. The [UI map](tour-map/TOUR-MAP.md) identifies the targets and their visibility conditions. [Approved tour copy and the tree](../src/tour/tourCopy.ts) are the source for the cards. The [tour report](TOUR-REPORT.md) records verification and the manual checklist.

## Paths by viewer state

- **Upload screen:** Rail → Open a drawing. The closing card highlights the upload section and explains **Choose PDF** and **Recent drawings**.
- **Team:** Rail → Open a drawing. The closing card highlights **Drawings** in the rail, which leads to the upload screen.
- **Drawing open without nodes:** Rail → Chat and its tabs → Drawing dock, toolbar, Run, More, and drawing → Help mode.
- **Drawing open with nodes:** Rail → Drawing dock, toolbar, Run, More, drawing, node tray, first node, and worksheet entry → Chat and its tabs → Help mode. Include the zoom-tag leaf when a chat-renderable Reasoning trace has zoom points.

A false condition omits its branch. Resolve the first visible match for repeated hooks. Treat hidden or zero-size targets as missing, show Loading during a bounded wait for mounting or navigation, then skip a missing conditional branch. A missing unconditional target shows **Do this first** with **Skip step**, which omits its descendants.

## Interaction and preferences

- **Take the tour** and **Replay the tour** are available in **Help and tour**. The first-run offer appears only with a ready drawing and no blocking run, dialog, worksheet, or manual review edit. **Not now** and **Skip tour** count as seen. Seen and gem settings are stored per user. The gem is off by default and excluded from review, worksheet, and sign-off screens, and is hidden while the Questions or Changes tab is the visible sidebar tab. However the tour ends (Esc, Skip, Done, a run, a dialog or a route change), focus returns to the Help button unless the user already moved it to a real element; Esc, Skip and Done always return it.
- The tour temporarily opens the rail overlay at 760 px and below and reveals chat for chat targets. Chat is a drawer below 1100 px. Keep the original rail, drawer, and tab state when the tour temporarily presents a panel. Hide the Quick guide while touring and restore it on exit.
- Keep the card inside the viewport and use a bottom sheet below 520 px. Pin the sheet to the top when it would cover the highlighted target. Measure again when the rail slide ends, so the highlight never stays at the mid-slide position. Maintain 44 px targets, keyboard navigation, focus return, and drawing pan and pinch. Respect reduced motion.
- The first node chip and the highlighted zoom chip can zoom and advance: each uses its own existing zoom handler, which is read-only. Other highlighted controls are read-only during the tour. The tour never invokes Run, Generate, Export, Accept, Reject, Delete, or Submit. Target app-owned wrappers around the drawing engine.
- With a drawing open, the final card highlights the **?** button and enables Help mode. **Done** leaves it on for trying tooltips. **Turn off and finish** turns it off. The upload path leaves the pre-tour Help mode setting in place.
- Reuse the current brand and shared UI components. The tour uses no external tour library, analytics, or changes to the drawing engine.

## Keeping the spec current

Follow [the project guidance](../CLAUDE.md) when changing a mapped UI surface. Update the map with the observed change, and update this spec alongside `src/tour/` and `e2e/tour.spec.ts` when the tour behavior changes. Run the mocked tests and record real-device checks in the report. Use no paid runs for verification.
