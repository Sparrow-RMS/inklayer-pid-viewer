# User-guided P&ID corrections through the sidebar

## Goal

Let an engineer investigate and correct the drawing interpretation while reviewing it, using either the sidebar or direct interaction with the drawing. Corrections must carry through to node boundaries and worksheet generation, with the engineer able to inspect evidence and undo changes. The system should work across drawings and preserve uncertainty where the evidence is ambiguous.

## What exists today

The sidebar is a LangGraph tool-calling agent in `agent/src/hazop_agent/chat.py`. It receives the current job ID, a node summary, conversation history and tools to list and show nodes, inspect the original validation report, merge or rename nodes, list edits and undo the last edit. Node edits live separately from the original step 3 output and use entity-set fingerprints to detect some stale edits. The viewer repaints after a merge, rename or undo. The worksheet interface supports manual row editing separately; generating a worksheet reads the server-side job's step 1, network, sheet and node artifacts.

The chatbot cannot inspect a PDF crop or full extraction/network artifacts, change pipe connections or line tags, reassign an entity, split a node, change a boundary, or edit worksheet rows through its current tools. Loading a step 3 JSON in the viewer paints it but does not by itself register matching source artifacts for the server-side chat. The validation report is from the original step 3, not a fresh validation of all reviewer edits. Node IDs and entity IDs are run-specific.

## User experience

1. The user selects an item, node, line segment or region on the drawing, or names it in chat: “This line goes to the tank nozzle, not the other header.” The viewer sends the selection and page coordinates along with the message. A typed request remains possible without a selection.
2. The assistant retrieves the relevant evidence, shows a crop with the proposed route or objects highlighted, and explains the current interpretation. It asks for clarification when the intended object or connection is ambiguous. It does not claim a drawing-derived connection is certain merely because the tracer listed it.
3. The assistant proposes a concrete before/after change and its expected effects. For a clear, explicitly requested correction, apply the change; use a preview or clarification for an ambiguous target or material side effects. Direct editing controls offer the same operations without chat.
4. The application validates and stores the correction, updates the drawing and node view, and marks affected worksheet material as requiring review. The engineer can inspect the change history, undo or redo it, and choose whether to regenerate affected drafts.

Example: a reviewer selects a line end and a nozzle. The assistant shows the proposed connection, the evidence on the drawing, and affected nodes. After the correction is applied, the view highlights the updated connection and marks impacted node descriptions and worksheet rows for review. The original extraction and worksheet history remain accessible.

## Inputs the assistant needs

- **Study identity and revision:** PDF content hash, page index, active job, node breakdown version and current correction revision. A viewer-imported node file must be associated with its matching server-side source artifacts before editing.
- **User context:** the message, conversation history, selected node/entity/segment, highlighted region, page coordinates and relevant active worksheet row. Convert display coordinates to the same rotated page frame used by the PDF and renderer; include the PDF revision in every selection.
- **Drawing evidence:** the original page and on-demand zoomed crops, drawing text where available, legend and supporting study documents. Include image and text provenance, and explicitly distinguish unreadable material from absent material.
- **Current effective interpretation:** entities with categories, tags, descriptions, geometry, anchors, conflicts and provenance; network spans, links, endpoints and direction evidence; node memberships, boundaries, deviations and validation findings; and relevant worksheet rows and their review state. Supply relevant subsets rather than the entire drawing at every turn.
- **Prior decisions:** reviewer corrections, evidence, reasons and their applicability to the current artifact revision. Distinguish model inference, automatic tracing, source text and human-confirmed observations.

## Tools and direct controls

Use narrowly scoped tools backed by the same application services as the manual UI. The model should propose structured changes; server code validates references and applies them. A free-form shell or model-authored scripts are not necessary for ordinary corrections.

| Capability | Read or edit tools | Manual control |
|---|---|---|
| Inspect | Find entities by tag, name or location; inspect node, pipe endpoint, connection, route, validation and worksheet; render a crop with overlay | Search, select, highlight, zoom and inspect |
| Correct inventory | Rename or correct a tag/category/description; mark uncertain or duplicate; split a mistakenly merged entity with explicit geometry and evidence | Select symbol or route and edit fields; choose components for a split |
| Correct network | Add, remove or change an endpoint connection or flow direction; retain route geometry and mark uncertainty | Select two endpoints or draw/adjust a route; set direction or unknown |
| Correct nodes | Split a node, merge, rename, assign or remove members, set boundaries and design intent | Select members and target nodes; set boundary on the drawing |
| Correct worksheet | Add or amend deviation, cause, consequence, safeguard or recommendation; mark reviewed | Existing worksheet editor, expanded with navigation from highlighted drawing item |
| Review | Preview a structured diff, list history, undo/redo, inspect stale edits and rerun validation | Change history, before/after overlay and undo/redo |

Do not infer a line is an off-page connector or two routes are the same solely from proximity, absence of a label or a tile edge. A correction must identify its source and confidence, and leave ambiguous alternatives available for review.

## Data and propagation

Keep original pipeline artifacts immutable. Add a versioned correction log per study and source drawing, with operation ID, author, time, reason, target and source fingerprints, previous and new values, evidence region, and dependencies. Build an effective view by applying valid corrections in order. Do not replay a correction on changed artifacts solely because an ID happens to match; detect mismatches and surface them for reattachment. Record conflicting edits and preserve undo/redo history.

Use the same effective inventory, connections and nodes for the drawing, chat, validation and step 4. The current step 4 reads raw `step1` and `step1-network`; merely changing the overlay will not affect its inputs. Add explicit readers for the corrected view and update generation to use them. Keep per-artifact revisions and a dependency map: an inventory or connection edit can affect processes, nodes and worksheets; a node edit can affect its worksheet; a worksheet-only edit need not rerun extraction. Show stale or affected results instead of silently replacing them. Preserve user-authored worksheet rows; regeneration should produce a reviewable draft with a diff, not discard existing content.

Refresh validation against the corrected state, keeping historical findings separate. Mark new claims as user-supplied, model-inferred or drawing-supported; do not silently turn them into engineering facts. Preserve the real document's absent or unverified C&E logic as such.

## Delivery sequence

1. **Consistent study and inspection.** Bind the displayed drawing, job and nodes to the same revision; provide selected-region context, crop rendering, entity/connection inspection and explicit confidence and provenance. Make current validation status visible.
2. **Correction infrastructure.** Add versioned structured edit records, effective-view readers, fingerprint checks, undo/redo and before/after previews. Exercise persistence and stale-edit behavior without model calls.
3. **Connections and inventory.** Implement manual and chat-driven correction of endpoints, direction, category, tags and merged entities. Show route geometry and avoid automatic changes to neighboring lines. Confirm that corrections appear in every consumer.
4. **Nodes.** Add split, member reassignment and boundary edits alongside existing merge/rename. Revalidate and flag impacted worksheets. Support ambiguous or shared boundary elements explicitly.
5. **Worksheets.** Give chat scoped access to worksheet edits and evidence. Generate a separate proposed revision from the effective corrected state, preserve existing reviewed rows and present differences before replacement.
6. **End-to-end evaluation.** Use the reviewed DG-010 key as one regression case and add drawings with different layouts, repeated tags, untagged connectors, rotated and scanned pages. Test multiple valid drawing conventions and negative cases before generalizing geometry rules. Measure correction accuracy, unwanted changes, persistence, stale handling, latency and cost.

## Acceptance checks

- A selected connection correction is visible in the UI, survives reload, is attributed and undoable, and is used by the next worksheet draft.
- A node split or member move updates boundaries and validation, and flags affected existing worksheet rows without losing them.
- A correction cannot be silently replayed against an incompatible new PDF or changed extraction; the user can inspect and reattach it.
- Crops and selected coordinates align on rotated and unrotated drawings; uncertain or conflicting evidence stays visible.
- Both chat and direct UI operations use the same validation and persistence path. Concurrent edits detect revision conflicts.
- Existing merge, rename, worksheet editing and unrelated drawings continue to work. Automated tests cover both expected changes and unintended changes to adjacent connections.
