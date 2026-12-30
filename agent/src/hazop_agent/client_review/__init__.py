"""Client review: check a client's node-marked P&ID against their HAZOP worksheet.

    python -m hazop_agent.client_review prepare marked.pdf worksheet.xlsx --run runs/x   # steps 1-5, writes judge/TASK.md
    (a model or a person answers judge/reply.json)
    python -m hazop_agent.client_review verify  --run runs/x                             # step 6: evidence checks, writes look/TASK.md and questions.json
    (a model or a person answers look/reply.json)
    python -m hazop_agent.client_review report  --run runs/x [--key key.json]            # step 7: findings.json, set_aside.json, report.html
    python -m hazop_agent.client_review.measure CASES --label L                          # scores cases with a known answer key (measure.py)

The second look checks the code findings about the drawing too. One that is wrong, or only about a node that is not on
this drawing, is set aside with the reason. It also says whether a safeguard of the failed item's loop depends on what
failed: until it does, that is "can't verify". Without an answer every finding stays.

A drawing that is only a picture is read by RapidOCR in a cloud sandbox (`prepare --sandbox` writes ocr/ and stops,
sandbox.py answers, `prepare` runs again) or else by Tesseract, and by the model (read/). Only what both readers read
can support an "incorrect" finding (reading.py).

Without a worksheet, `prepare marked.pdf --run runs/x` is the whole run: it lists what the drawing shows, node by node
(report.html, extraction.xlsx, extraction.json), and compares and judges nothing.

Over HTTP: api.py, under /agent/client-review, where the pipeline's model answers the two tasks (ask.py).

Every distance is in text heights of the sheet at hand, never in points, and no step may name a tag, a drawing or a
coordinate: tests/test_client_review.py fails if the code contains any tag from the test drawings.
"""
