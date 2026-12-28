# Item a: "Inklayer" hit list (branding)

Scan: `rg -i inklayer src index.html public e2e agent docs --glob "!*.lock" --glob "!package*.json"` (agent and docs added to the spec scan because exports and the billing CSV live there).

## Visible: changed
| Where | Was | Now |
|---|---|---|
| index.html `<title>` | Inklayer P&ID Viewer | P&ID Viewer · Sparrow RMS |
| src/Portal.tsx `Brand` (header, every dashboard page) | Inklayer / P&ID VIEWER V4.2 | `SparrowLockup` module "P&ID Viewer"; V4.2 moved to About |
| src/Portal.tsx showcase paragraph (login page) | Inklayer divides it into nodes | Sparrow divides it into nodes |
| src/Operator.tsx `Brand` (operator console) | Inklayer / OPERATOR CONSOLE | `SparrowLockup` module "Operator console" |
| src/Operator.tsx tenant key confirm | only reach InkLayer through | only reach Sparrow RMS through |
| src/components/PipelineRunDialog.tsx promo | Inklayer traces ... paints | `RUN_PROMO_TEXT` = Sparrow traces ... marks |
| src/components/PipelineRunDialog.tsx dots aria-label | About Inklayer | About Sparrow RMS (screen reader name, not drawn) |
| agent xlsx_templates/sparrow/template.json footer | Created by Inklayer by Sparrow RMS | Created by Sparrow RMS |
| agent worksheet_xlsx.py (new) | workbook properties default to "openpyxl" | creator Sparrow RMS, title = template title |
| src/lib/exportFlatPdf.ts (new) | pdf-lib default producer | Creator and Producer Sparrow RMS (PDF title left as the drawing's own) |
| agent operators.py + src/lib/operatorApi.ts | inklayer-billing-YYYY-MM.csv | sparrow-billing-YYYY-MM.csv (test_usage.py updated) |

## Visible: not changed, and why
- node_modules/inklayer-react: console.warn/console.error texts only ("InkLayer could not inspect...", "InkLayer annotation permission resolver failed."). Not shown in the UI. Package, not forked.
- Library DOM class names (InkLayer_Annotator_*, _InkLayerViewer_*, InkLayer-viewer-sidebar): CSS/DOM hooks, not text.
- PDF annotation key InkLayerType inside exported PDFs: a PDF dictionary key, not shown to users.
- PipelineRunDialog COMPANY block ("Built by Sparrow", placeholder "Add a two-line description of Sparrow here..."): says Sparrow, not Inklayer, but it is placeholder copy. Left for item f (panel removed there). See open questions.

## Internal: left alone
- Package and imports: inklayer-react, `inklayer-react/style`, package.json name.
- Storage keys: inklayer.session, inklayer.user, inklayer.operator, inklayer.operator.session (agentClient.ts, operatorApi.ts, Portal.tsx, e2e).
- Window events: inklayer:new-file, inklayer:flush-deletes, inklayer:forbidden.
- Annotation source tag 'inklayer' and SHAPE_GROUP_NAME InkLayer_Annotator_shape_group (annotationFromNode.ts, nodeHoverFade.ts, exportFlatPdf.ts, e2e selectors).
- Code comments in src, agent, e2e, docs.
- e2e helpers and specs (only the new header check in e2e/session.spec.ts is added).
- Operator API route paths (/agent/operator/...) contain no inklayer text; the file name is the only visible change.

## After build
Run `rg -i inklayer dist` after `npm run build`; result is recorded in the report (expect index bundles with storage keys, event names and library classes only).
