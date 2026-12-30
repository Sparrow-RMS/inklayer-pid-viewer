# Picture drawings are read by RapidOCR in an E2B sandbox, and by the AI

Directed by the user 2026-12-29: OCR must not run on our server; use E2B as `C:\Apoorav\inklayer-harness` does
(`agent/src/hazop_agent/harness/e2b_shell.py`), test, then solidify the pipeline.

## Measured (one drawing, 26 labels picked by hand, so treat as indicative)
| Reader | Labels read |
|---|---|
| Tesseract | 0 |
| RapidOCR, page as it is | 13 |
| RapidOCR, colour faded, plus small letters above numbers | 19 |
| AI model, four runs | 14 to 19 |
| RapidOCR and AI together: either / both | 22-25 / 11-13 |

Sandbox: template `client-review-ocr` (built: python 3.12, rapidocr-onnxruntime, pymupdf, headless opencv, 2 vCPU,
4 GB), internet off, about 85 s and 600 MB peak a sheet. What worked: tiles at 3x and 6x the picture's own
sharpness, once as it is and once with `rgb.max(2)`; recognition without detection on the band above each bare number
(1.25 text heights, rendered at 12x). RapidOCR drops hyphens (`AB4321100CD9-001A`).

## Design
- For picture pages only, the server sends the pages to the sandbox and gets back words with boxes and confidence.
  Text PDFs never go to E2B.
- The sandbox gets only the drawing (never the workbook), has no internet and no keys, and is killed after the run.
- RapidOCR replaces Tesseract on the server. Without an E2B key or when the sandbox fails: Tesseract if installed,
  else the run stops and says why. The report says which reader was used.
- The AI reads the tiles too (as now). Two independent readers:
  - **Present:** either reader saw it (hyphens and spaces ignored). So it is not reported as missing.
  - **Certain:** both read the same. Only certain text can support an "incorrect" finding (wrong drawing number,
    typo, never mentioned, duplicate). One reader only: "can't verify".
- The template build script lives in the repo.

## Not in scope
Running the rest of the pipeline in the sandbox; better node-marking detection.

## Risks
- Client drawings leave our server for E2B (and, as before, for the model provider).
- The preprocessing was chosen on one drawing.
- A sandbox adds time and a little cost per picture review, and a second outside service that can be down.
