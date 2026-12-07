# Q2 Answering handoff · 2026-12-03

> **Superseded 2026-12-07.** The test approach below was agreed and finished (general prompt rules, live tests on realistic answers; Q2 is marked done in `docs/ROADMAP.md`). Kept for the H1/H17 batch details. Do not resume from this file: use `docs/phase-2-handoff.md`.

## Where to resume

The user paused the current test approach after the H1 run. Their feedback was: “Working on the prompt of the user and then creating prompt changes is a wrong approach.” We supplied suggested reviewer wording, inspected the output, then edited the agent prompt for that case. The resulting reruns show what happened on those answers. They do not establish that Q2 works across normal reviewer answers.

Start the next session by agreeing on how to test Q2 before running another batch or editing the prompt. The user wants real DG-004 data and realistic reviewer answers. A possible starting point is to define the expected behavior from the question and available evidence, freeze the implementation during baseline runs, and record reviewer answers as given. Diagnose failures against the saved answer, extraction, model output, and application state. Decide where a fix belongs before changing anything. Use different real answers to verify that a fix generalizes. The revised test method is still open for discussion.

No code was reverted or changed while preparing this handoff. The last H1 prompt edit remains in the workspace, and its staged live retest has zero submissions. Do not treat the previous instruction to resend H1 as the next task.

## Live findings on DG-004

| Check | Batch | Observed result |
| --- | --- | --- |
| D2, explicitly requested tag check | `d0425280-5aff-453c-a5a2-b711f19bdd6a` | Flagged FA-004 on TK-05 only and retained both equipment records. |
| D1, confirmation of existing N9 records | `6058ac0d-1cfd-4dc7-8de5-c7ab95e09c55` → `2e191758-8416-4179-b364-06ec83140b04` | Baseline created an N5 warning to record a confirmation. The same answer on the staged fix produced a read-only `no_change` outcome and resolved D1 without editing either N9 record. The baseline model’s stated reason was to record the confirmation while leaving the records alone. The original reply schema lacked a no-change outcome. |
| H2, missing approved level data | `c757a06c-52fa-4cbd-9429-6587257e5b76` | Retained the stated 18 m tank height, left setpoints and overflow unresolved, and asked for approved source data. |
| H17, one named tank | `15b036d0-b0c4-40fe-97d1-0df9a6465aa3` → `d100e4dd-d021-497b-afc9-e39039ff2e0c` | Baseline proposed five node flags although the answer identified TK-02. The same answer on the staged fix proposed one flag at TK-02 N7 and an unresolved outcome for routing. Accepting the flag in the isolated copy left H17 unresolved. |
| H17, ambiguous target | `f2e8f282-9bfd-4ebb-a71a-3cbc241e4b00` → `afab53d1-dbd4-48bc-8b88-07072faadb48` | First run acknowledged the ambiguity but put a flag on N1 because it held a shared drain issue. After a prompt edit, the same answer yielded one unresolved outcome requesting an identifier and the drain source, with zero flags or edits. |
| H17, two named tanks | `f915ac1f-67b2-4c3d-9388-d97afe4cdafd` | Proposed flags for TK-02 N7 (`tk02-e75`) and TK-03 N7 (`tk03-e33`), and one unresolved outcome for routing and containment. Zero connection edits. Both flags remain pending in the isolated copy. |
| H1, missing approved cause-and-effect entry | `01faefb4-1bf6-44e8-89cd-333650c515d8` | The answer identified drawn links from TK-02 I-04 to XV-008 and XV-009 and asked to leave the logic open. The agent preserved those links, asked for the approved cause-and-effect entry, and proposed no trip logic. It also proposed an I-04 `add_flag` that repeated the missing evidence and put H1 into “changes to review.” Nothing was applied. The subsequent prompt edit has yet to be checked live. |

Six planned hand tests remain open after D1 passed the no-change check. They cover choices and “I don’t know,” level fields and answer reuse, distant connections, dependent interlock cards and invalid groups, rejected-proposal retries, and preview failure isolation. H17 scope checks, the H2 missing-data control, and the H1 missing-evidence check cover different behavior from those open tests. DG-004 currently lacks the approved level schedule, drain routing document, and cause-and-effect matrix needed for verified values, destinations, and trip logic.

## Workspace and run state

- The main workspace is `C:/Apoorav/inklayer-pid-viewer`. It has preexisting tracked edits and untracked review code. Preserve those changes when inspecting or revising Q2.
- The D1 implementation adds `no_change` as a recorded, read-only outcome across the agent schema, store and viewer. The H17 implementation uses the answer to scope proposals and keeps a question unresolved after a partial edit is accepted if the latest batch includes an unresolved outcome. Those changes are in the main workspace. Reversible snapshots are in `data/q2-d7-work/q2-d7-no-change.patch` and `data/q2-d7-work/q2-d7-h17.patch`. They predate the later ambiguous-H17 and H1 prompt edits in `agent/src/hazop_agent/review/prompts.py`.
- After the last H1 prompt edit, `agent/.venv/Scripts/python.exe -m pytest -q agent/tests/test_review_store.py agent/tests/test_review_changes.py` reported 50 passed. These tests verify review behavior in code. The latest H1 model response remains unverified.
- The real DG-004 job is `data/jobs/hw037-350-e-pr-dg-004-rev-b-clean-1-cca3b9742e1b-h20261201t110608z`, with 22 review items and the actual PDF/extraction. The older `drawing-cca3b9742e1b-h20261201t040253z` run lacks D1 and D2.
- At handoff the regular viewer was on `http://localhost:5173` and its agent on `127.0.0.1:4002`. The regular Python process was started before the Q2 patches. Verify the loaded version before using it for any later test.
- The isolated test copies are under `%TEMP%`. `inklayer-dg004-answering-3BISfj` at `127.0.0.1:5186` holds the failed ambiguous H17 run. `inklayer-dg004-answering-TZTmLW` at `127.0.0.1:5187` holds the ambiguous H17 pass, the two-tank follow-up, and the H1 result. `inklayer-dg004-answering-nxCZAj` at `127.0.0.1:5188` is the unused H1 retest with the latest prompt. The results are in each copy’s `jobs/<job-id>/review.json`. The staged services may need to be relaunched in a new session. Opening the viewer made no model call.

## References and UI follow-ups

- [Roadmap and batch findings](ROADMAP.md)
- [Phase 2 hand tests, examples, and annotated drawings](phase-2.html). Use [Lavish](http://127.0.0.1:4387/session/bdaec1c27ab0a73d) to preview or present this HTML.
- [R2.7 UI issues](review-ideas.md). The user wants the sidebar redesigned, readable change messages in place of raw JSON, card-specific findings, a Save control below answers, and the agent’s response inside the originating question. For follow-ups, show submitted answers in order alongside their responses and provide a separate blank field for the next answer. These are documented follow-ups.
