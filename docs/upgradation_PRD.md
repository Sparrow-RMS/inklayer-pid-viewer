# Upgradation PRD: smarter worksheet drafting for HAZOP nodes

**Status:** proposal, not built · **Date:** 2026-11-20 · **Area:** `agent/` step 4 (worksheet drafting), then the review workflow

## 1. Summary
Step 4 drafts each node's HAZOP worksheet with one model call. The required deviations are already fixed by code; what can be better is the content under them: causes, consequences, safeguards and recommendations. A real HAZOP team catches more because several disciplines look at each deviation.

We considered a council of four specialist agents. We recommend starting with **one agent that walks every deviation through four discipline "lenses"**, followed by **one independent challenger call**: 2 calls per node instead of 6–7. The council stays as an upgrade we switch on only if a benchmark against accepted HAZOP reports shows the single agent misses causes the council would catch. Both modes produce the same output, so switching is a setting.

## 2. Problem and goals
**Problem.** Step 4 drafts read well but can miss causes outside one way of thinking (for example, operator error, or a safeguard that fails along with the cause). Every miss costs meeting time or, worse, is never raised.

**Goals**
- More of the causes, safeguards and recommendations a full team would raise, per required deviation.
- Every safeguard is independent of the cause it answers.
- Every gap ends in a recommendation or an explicit flag.
- The reviewer can see where each cause came from and what is still uncertain.
- Bounded cost and wait per node.

**Non-goals**
- The AI rating severity or likelihood, approving, or closing recommendations.
- Changing steps 1–3 (extraction, tracing, classification, nodes).
- Replacing the HAZOP team.

## 3. Current state (what exists today)
| Piece | Where | What it does |
|---|---|---|
| Required deviations | `agent/src/hazop_agent/pipeline/step3/rules.py`: `required_parameters()`, `EQUIPMENT_PARAMETERS`, `REQUIRED_GUIDEWORDS` | Node items → parameters (a tank gives level, pressure, temperature, composition; a line gives flow) → guide words. Same result every run. |
| Coverage check | `rules.py`: `parameter_coverage_findings()` (V6) | Warns if step 3's `keyDeviations` miss a required pair. |
| Drafting | `pipeline/step4/generate.py`: `generate()` → one `structured_call` | Inputs from `node_inputs()`: node fields, required deviations, style reference (`pipeline/samples.py`), node inventory, C&E table, traced pipe links, study documents, a crop of the drawing. |
| Prompt and schema | `pipeline/step4/prompts.py`: `WORKSHEET_SYSTEM_PROMPT`, `WORKSHEET_SCHEMA` | Deviation → causes → consequences → safeguards + recommendation. No S × L. |
| Draft checks | `generate.py`: `check()` | Causes with no tag, tags not on the drawing, required deviations not drafted → warnings. |
| Rows | `generate.py`: `to_drafts()`; `worksheets.py` | Converted to rows, saved in `hazop.sqlite3`, numbered by position on display. |
| Trigger | `POST /agent/hazop/studies/{study}/nodes/{nodeId}/generate` (`worksheets.py`) | One node at a time, on click; ~1–3 min per call. |
| Model wrapper | `pipeline/llm.py`: `structured_call`, `map_limit`, `model_name()` (`PIPELINE_MODEL`) | Strict JSON-schema calls, bounded concurrency. |

## 4. Glossary
- **Parameter:** what you'd measure: flow, level, pressure, temperature, composition, mixing.
- **Guide word:** how it goes wrong: NO, MORE, LESS, REVERSE, OTHER THAN, AS WELL AS, PART OF.
- **Deviation:** parameter + guide word written for the node, e.g. Level · MORE = "High level in T-101".
- **Chain:** cause → deviation → consequence → safeguards → recommendation.
- **Lens:** one discipline's way of looking for causes (process, instrument & control, operations, mechanical / integrity).

## 5. Design

### 5.1 One agent or four? (decision)
| | Mode A: one multi-lens agent + challenger | Mode B: council (4 specialists + chair + challenger) |
|---|---|---|
| Calls per node | 2 (3 with the repair) | 6–7 |
| Wait | ~2–3 sequential calls | ~3–4 sequential calls (specialists in parallel, then chair, challenger, repair) |
| Coherence | One mind; no merge, no duplicates | Needs a merge; duplicates and conflicts to resolve |
| Independence | Lenses share one context, so the first idea can anchor the rest; the separate challenger adds one independent view | Four independent views; disagreements become visible |
| Output length | 11 deviations × 4 lenses in one answer; later deviations may get thinner | Each specialist's answer is shorter and focused |
| Where a cause came from | `lens` is self-reported | `proposedBy` is which agent said it |
| Build effort | Prompt + schema change in `generate.py`, one more call | New LangGraph subgraph (fan-out / fan-in), chair prompt, merge logic |

**Decision.** Default to Mode A. One agent is cheaper, faster and more coherent. The one thing it loses, independence, is mostly restored by a challenger that runs in a fresh context and did not write the draft. Move to Mode B only under the upgrade rule in section 8.

### 5.2 Mode A: the multi-lens drafter
- Same inputs as today (`node_inputs()`), same call wrapper (`structured_call`).
- The prompt (Appendix A) makes the agent walk **every required deviation through all four lenses, in order**. A lens that adds nothing is recorded as such, so the walk can't be silently skipped.
- Schema additions to `WORKSHEET_SCHEMA`:
  - per cause: `lens` ∈ {process, instrument_control, operations, mechanical}
  - per deviation: `lensesWithNothingNew` (array of the same values)
- The output is otherwise unchanged, so `check()`, `to_drafts()` and the worksheet keep working.

### 5.3 The challenger and one repair round
1. **Challenger** (Appendix B): a separate call with the same inputs plus the draft. It returns findings only (missing cause, safeguard not independent, safeguard doesn't answer that consequence, invented tag, weak "not credible", missing recommendation, wrong consequence). It never rewrites the draft.
2. **Repair**: the drafter is called once more with the draft and the findings. It applies the findings it agrees with and gives a reason for each one it rejects.
3. **Leftovers** (rejected or unresolved findings) become **flags** for the reviewer. No second round.

### 5.4 Mode B: the council (upgrade path)
- 4 specialists run in parallel, each with the Mode A prompt restricted to one lens, all 11 required deviations, and no view of the others.
- The **chair** merges under each deviation: drops duplicates, records `proposedBy`, and writes `disagreements` (e.g. "does the flow meter count as a safeguard?") instead of choosing.
- Then the same challenger, repair and code checks as Mode A.
- LangGraph shape: `prepare` → 4 specialist nodes (fan-out) → `add_edge(ROLES, 'chair')` (fan-in) → `challenger` → conditional back to `chair` once → `checks` → END.

### 5.5 Setting
`HAZOP_DRAFT_MODE=single|council` (default `single`), documented in `agent/.env.example` when built. Per-role model override optional (cheaper model for specialists).

### 5.6 Worked example (repo's synthetic sample `agent/tests/fixtures/pid-sample.pdf`)
Node: charge pumps P-101A/B. Required: flow NO, MORE, LESS, REVERSE; pressure MORE, LESS.
For **flow · NO**, the four lenses:
- process: T-101 runs down to low level, so the pumps lose suction
- instrument & control: FIC-202 or FCV-202 fails closed
- operations: HV-201 left closed on the suction
- mechanical: P-101A trips and P-101B fails to auto-start (Note 2)

The challenger then flags: "LIC-101 is listed as the safeguard for the low-level cause, but LIC-101 failing *is* that cause: not independent." The repair replaces it with a recommendation for an independent low-low level trip.

### 5.7 Generate all nodes
Add "Generate all accepted nodes": run each node's drafting in parallel with `map_limit` (`pipeline/llm.py`), bounded concurrency. This is the main wall-clock saving.

## 6. Checks
| Where | Check | Run by | Status | On failure |
|---|---|---|---|---|
| After step 3 | V1 coverage, V2 interlock map, V3 C&E consistency, V4 protection gaps, V5 boundaries, V6 parameter coverage, V7 design pressure, R6 revised scope | code | exists | One repair pass, then the validation report |
| Before drafting | Node accepted by a reviewer | human | new rule | "Generate" disabled until accepted |
| Drafter input | Required deviations from `rules.py` tables | code | exists | none: fixed input |
| After draft | Each cause names a tag; each tag is on the drawing; each required deviation is drafted | code, `check()` | exists | Flag |
| After draft | Every deviation has all 4 lenses either used or listed in `lensesWithNothingNew` | code | new | Flag |
| After draft | **Independence**: a safeguard's tag is not one of its cause's tags or in the same control loop (loops from `rules.py` `control_loops()`) | code | new | Flag |
| After draft | **Gap needs action**: a consequence with no safeguards has a recommendation | code | new | Flag |
| After draft | "Not credible" has a reason and no consequences; other causes have at least one consequence | code | new | Flag |
| Challenger | Missing causes, non-independent or irrelevant safeguards, invented tags, wrong consequences | agent | new | One repair; leftovers become flags |
| Council only | Specialist disagreements | code reads `disagreements` | new | Flag |
| All nodes drafted | Boundary cases studied once; "studied in Nx" references exist | cross-node agent + code | later phase | Flag on both nodes |
| All nodes drafted | Missing information (e.g. nozzle with no instrument drawn, unpiped nozzle, missing document) | missing-info agent | later phase | Question in the study package |
| Sign-off | Every flag resolved or acknowledged; S × L entered by the team | human | new rule | Sign-off blocked |

## 7. Data changes
- Draft JSON: `lens` per cause, `lensesWithNothingNew` per deviation; council adds `proposedBy` and `disagreements`.
- Artifact `step4-worksheet-<nodeId>` (already written by `generate()`) also keeps the challenger findings, the repair notes and the mode used.
- Flags: a list per node with source (check / challenger / council), text, and status (open / resolved / acknowledged, by whom, when).
- Worksheet DB and UI: a small lens chip on each cause and a flags panel. Existing tables otherwise unchanged.

## 8. Benchmark and success metrics
**Benchmark.** Drawings that have an accepted HAZOP report (the reports already read by `pipeline/samples.py`). Run each mode on the same nodes and compare to the accepted rows for the same deviations.

**Metrics** per mode:
- Recall: share of accepted causes and recommendations the draft also raises (matched per parameter + guide word).
- Precision: `check()` warnings per node (untagged causes, invented tags).
- Independence violations caught or missed.
- Reviewer effort (once live): share of drafted rows deleted or rewritten.
- Calls, cost and wait per node.

**Upgrade rule.** Switch the default to the council only if it beats Mode A on recall by an agreed margin (open question 1) without raising invented-tag warnings, at a cost the team accepts.

**Baseline first.** Phase 0 measures today's single call so Mode A's gain is known.

## 9. Workflow roadmap (from `agentic-workflow-ideation.md`)
| Ideation stage | HAZOP version |
|---|---|
| Instruction | Upload the P&ID and study documents; or a chat request |
| Workflow | The pipeline graph and `node_rules.md`, plus this drafting workflow, as data with autonomy limits |
| Bot | One owner: "HAZOP Bot" (pipeline + drafting + chat) |
| Implementation | Steps 1–3, then drafting (Mode A or B), challenger, checks; missing-info questions put the run in "waiting for input" |
| Review (human) | Gate 1: nodes accepted. Gate 2: worksheet reviewed, flags resolved, "request changes" sends comments back to the drafter |
| Approval & finish | Team rates S × L and signs off; the bot reminds recommendation owners until each is closed by a person |

Later additions: a run state machine (received → in progress ⇄ waiting for input → in review → approved / rejected → follow-up → finished), an audit trail recording bot vs human for every action, and reminders.

## 10. Phases
| Phase | Scope | Done when |
|---|---|---|
| 0 | Benchmark harness; baseline of today's single call | Baseline numbers recorded |
| 1 | Mode A prompt + schema, challenger + one repair, new code checks, "Generate all accepted nodes" | Beats baseline recall; no rise in invented tags |
| 2 | Flags with status, gate 1 and gate 2 rules, lens chips and flags panel in the UI | Sign-off blocked by open flags |
| 3 | Mode B council behind `HAZOP_DRAFT_MODE` | Benchmark run; upgrade rule applied |
| 4 | Cross-node agent, missing-info agent, audit trail, recommendation reminders | Each live with its own check |

## 11. Guardrails
1. Agents prepare, humans decide. The AI never rates S × L, accepts nodes, signs off or closes recommendations.
2. Failed checks and challenger leftovers become flags; nothing safety-relevant is silently fixed.
3. Tags only from the inventory or C&E table; anything unreadable is "UNVERIFIED".
4. More calls send the same client drawings and documents to the model provider more often; the same data rules apply.
5. Bounded loops: one repair round per node.

## 12. Risks and open questions
1. What recall margin justifies the council's extra cost?
2. Which model per role (drafter, challenger, specialists)?
3. Acceptable wait per node, and for "generate all"?
4. Is self-reported `lens` trustworthy enough, or do we need the council's real provenance?
5. Who can resolve or acknowledge a flag, and does it need a reason?
6. Does a long 4-lens answer degrade the last deviations? (Mitigation if so: split the call per parameter.)

## Appendix A: proposed drafter prompt (Mode A)
Keeps today's `WORKSHEET_SYSTEM_PROMPT` (`step4/prompts.py`) and adds this section after "What to write":

```
## Look through four lenses
A HAZOP team finds causes because several disciplines look at each deviation.
For EVERY deviation, look for causes through each lens below, in this order,
before you move to the next deviation:

1. PROCESS: what adds or removes material, energy or pressure in this node;
   upsets arriving at its boundaries from upstream or downstream.
2. INSTRUMENT & CONTROL: every control loop, transmitter, trip, interlock and
   C&E row in the node. Each can fail high, fail low, freeze or be bypassed.
3. OPERATIONS: what people do: a valve left open or closed, a wrong line-up,
   a wrong sequence or operating mode, start-up, shutdown, maintenance, and
   the procedures in the study documents.
4. MECHANICAL / INTEGRITY: what equipment does when it breaks: pump seal or
   bearing failure, a check valve passing, a blocked strainer or vent,
   corrosion, design pressure or temperature exceeded.

Put the lens that found each cause in "lens". If a lens finds nothing new for
a deviation, list it in "lensesWithNothingNew" for that deviation; never skip
a lens silently. Do not repeat a cause under a second lens.

A safeguard must be independent of the cause: a loop, instrument or valve
that has failed as the cause cannot also be its safeguard.
```

## Appendix B: proposed challenger prompt
```
You are the challenger in a HAZOP review. Another analyst drafted the
worksheet for ONE node. You did not write it. Your job is to find what is
wrong or missing, not to rewrite it.

You get the same inputs the analyst had (the node, its required deviations,
inventory, C&E table, traced pipe links, documents, drawing image) and the
draft.

Report each problem as a finding of one type:
- MISSING_CAUSE: a credible cause of a required deviation that the draft
  does not list, from any lens. Name the tag where it happens.
- NOT_INDEPENDENT: a safeguard that fails together with the cause (same
  loop, instrument or valve).
- DOES_NOT_ANSWER: a safeguard that does not act on that consequence (an
  indication with no alarm or operator action; a device on other equipment).
- INVENTED: a tag not in the inventory or C&E table, or a value not shown.
- WEAK_NOT_CREDIBLE: "not credible" without a reason the drawing supports.
- MISSING_RECOMMENDATION: safeguards missing or not enough, but no
  recommendation.
- WRONG_CONSEQUENCE: a consequence judged as if safeguards acted, or
  physically wrong.

For each finding give: type, the deviation (parameter and guide word), the
cause it refers to ("" for MISSING_CAUSE), the tags involved, what is wrong,
and a suggested fix. Return no findings if the draft is sound. Do not rate
severity or likelihood.
```

## Appendix C: council chair prompt (Mode B, summary)
"Merge four specialists' drafts for one node. Under each required deviation, keep every distinct cause, merge causes that describe the same failure at the same tag, and record in `proposedBy` every specialist who raised it. Where specialists disagree on a safety judgement (whether a safeguard counts, whether a cause is credible), keep both views in `disagreements`; do not choose. Output the worksheet format."
