# The judge checks every finding against the drawing

Approved 2026-12-29.

## Why
The code checks can report things that do not belong to the uploaded drawing (a workbook often covers more than one
sheet). The judge sees those findings only as text, so that it does not repeat them, and cannot remove any.

## What
The existing second look (`client_review/judge.py`, `ask.py`) also checks the code findings, on crops cut from the
word boxes (PDF text, OCR or model reading).

- A finding is set aside when it is about a node or equipment that is not on this drawing, or the crop shows it is wrong.
- A tag missing from a node that **is** on the drawing stays: it may be a real error.
- Unsure, failed call, no key, or `judge=false`: the finding stays.
- A node that is not marked but cites this drawing (the same match as the drawing-number check) always stays, with its
  findings, and the judge is not asked about it. A node that cites another drawing, or none, goes to the judge.
- Set-aside findings are listed collapsed under "Set aside" with the judge's reason. They leave the counts and the
  marked drawing. Nothing is deleted.

## Approaches
1. Extend the second look (chosen): reuses crops and verdicts; some extra model calls, more on large reviews.
2. Put it all into the first judging call: fewer calls, but that call already carries the whole worksheet and sheet
   pictures, so less attention per finding and the size limits come sooner.

## Not in scope
The other review findings, better OCR, new OCR engines, UI beyond the report.

## Left to the builder
Batching the crops within the picture and text limits, and how a finding is matched to word boxes.
