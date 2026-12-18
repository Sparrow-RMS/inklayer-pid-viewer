# Project guidance

## UI map and Help tour

Before changing the viewer, navigation, chat, or worksheet UI, read [the UI map](revamp-notes/tour-map/TOUR-MAP.md) and [the Help tour spec](revamp-notes/SPEC-tour.md). Use the map to find owning components, entry points, state requirements, and existing `data-tour` targets. For worksheet work, map the current worksheet flow and the viewer entry into it before changing either.

When a change moves a control, changes its label, affects its visibility or layout, or introduces a new route or state, update the relevant map entries in the same change. Record component paths, stable hooks, visibility conditions, and the layouts you verified. Label observations from the browser and conclusions from code separately.

Check whether the change affects an existing tour step or its navigation, skip logic, or approved wording. Preserve stable hooks when they still describe the same control. If the tour behavior changes, update the tour spec, implementation, and relevant mocked tests together. The map can describe worksheet actions even when the tour only highlights the entry point. Exercise the UI read-only or with mocks and keep real drawing captures local.
