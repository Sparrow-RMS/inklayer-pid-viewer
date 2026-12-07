# PRD: Multi-lens HAZOP worksheet drafting with independent challenge

**Status:** proposed  
**Date:** 2026-11-20  
**Owner:** HAZOP pipeline team  
**Scope:** Step 4 worksheet drafting only. Steps 1–3 (P&ID extraction, tracing, process classification and HAZOP-node generation) are unchanged.

## 1. Summary

Today, Step 4 creates a HAZOP worksheet draft for one selected node with one model call. It produces useful rows, but a single unconstrained pass can miss causes that an operations, controls or mechanical reviewer would have raised.

This proposal upgrades Step 4 with a low-cost, bounded workflow:

```text
accepted node
   │
   ├─ prepare fixed evidence and required deviations
   │
   ├─ multi-lens drafter (one agent / one call)
   │     process → instrument & control → operations → mechanical / integrity
   │
   ├─ independent challenger (one fresh call)
   │
   ├─ repair once, only if findings exist (one call maximum)
   │
   └─ code checks + reviewer-visible flags → worksheet draft
```

The default is **one agent with four explicit discipline lenses**, plus a separate challenger. A four-specialist council is not part of this release; it remains a benchmark-driven fallback if this design proves insufficient.

## 2. Problem

The current drafter can write coherent rows, but coherence is not coverage. It may:

- focus on process causes and overlook a failed transmitter, bypassed interlock, or bad line-up;
- reuse the failed item as its own safeguard;
- omit a recommendation when protection is absent or inadequate;
- provide no visible indication that a discipline found nothing new;
- leave the reviewer to discover omissions without an independent critique.

These are drafting-assistance gaps. The tool must not replace HAZOP-team judgement, calculate risk rankings, accept nodes, sign off a worksheet, or close recommendations.

## 3. Goals and non-goals

### Goals

1. Raise more credible, drawing-grounded causes and recommendations for every required deviation.
2. Make the drafter examine every deviation through four named lenses.
3. Ensure each safeguard is independent of the cause it mitigates.
4. Give reviewers a visible record of warnings and unresolved challenger findings.
5. Bound the work to two calls in the normal case and three calls in the repair case.
6. Preserve the existing worksheet row shape so the UI and database continue to work.

### Non-goals

- Change LangGraph Steps 1–3 or HAZOP-node boundaries.
- Generate severity, likelihood, risk rankings, acceptance or sign-off decisions.
- Replace the reviewer or HAZOP meeting.
- Introduce a four-agent council in the first release.
- Attempt unlimited drafting/review loops.

## 4. Current baseline

The current endpoint drafts one node at a time:

```text
POST /agent/hazop/studies/{study}/nodes/{nodeId}/generate
```

`pipeline/step4/generate.py` sends a single structured call containing:

- the reviewed node’s fields and required deviations;
- the node’s extracted entity inventory;
- traced pipe links;
- C&E/interlock information;
- study-package documents;
- a crop of the P&ID around the node;
- optional accepted-report style references.

It then checks for untagged causes, tags that are not on the drawing and required deviations not drafted. Rows are persisted through `worksheets.py`.

## 5. Proposed workflow

### 5.1 Preparation

Do not ask the model to decide what must be studied. Code provides the fixed inputs:

- selected, accepted node and its final reviewer edits;
- required parameter + guideword deviations from `step3/rules.py`;
- inventory, tags, interlocks, control loops and traced links;
- study documents and P&ID crop;
- known/unverified evidence markers.

If node acceptance is enforced in the UI, the Generate action is disabled until a reviewer accepts the node. Until then, current behavior may remain available behind a compatibility setting.

### 5.2 Multi-lens drafter — one agent

The drafter handles every required deviation in this order:

1. **Process:** material, energy and pressure balances; inlet/outlet disturbances; upstream/downstream effects.
2. **Instrument and control:** transmitters, control loops, trips, interlocks, alarms, final elements and bypass/failure states.
3. **Operations:** incorrect valve line-up, start-up/shutdown, maintenance, bypasses, sequencing and operating mode.
4. **Mechanical and integrity:** equipment failure, corrosion, blocked strainers/vents, check-valve passing, seal/bearing failure and pressure/temperature limits.

For every cause the output records the lens that found it. If a lens contributes no distinct cause for a deviation, it must appear in `lensesWithNothingNew`; it cannot be silently skipped.

The output keeps the existing hierarchy:

```text
deviation → cause → consequence → safeguards + recommendation
```

### 5.3 Independent challenger — one separate agent

The challenger receives the same evidence and the completed draft, but not the drafter’s hidden reasoning. It does not rewrite the worksheet. It returns structured findings only:

- `MISSING_CAUSE`
- `NOT_INDEPENDENT`
- `DOES_NOT_ANSWER`
- `INVENTED`
- `WEAK_NOT_CREDIBLE`
- `MISSING_RECOMMENDATION`
- `WRONG_CONSEQUENCE`

Each finding identifies the deviation, tags involved, problem and suggested correction. “No findings” is a valid result.

### 5.4 One repair round

If the challenger produces findings, the drafter receives the original draft plus findings and may revise it once. It records, per finding:

- `applied` — and the changed row/deviation; or
- `rejected` — with a drawing- or document-grounded reason.

There is no second challenge or repair. Unapplied, rejected and unresolved findings become flags for a human reviewer.

### 5.5 Deterministic checks and flags

Code checks the repaired draft, or the original draft if no repair runs:

- every required deviation is drafted;
- each non-"not credible" cause names at least one tag;
- named tags occur in the entity inventory or C&E data;
- all four lenses were used or explicitly marked as adding nothing;
- a safeguard is not the failed cause tag and is not in the same known control loop;
- a consequence without safeguards has a recommendation;
- a "not credible" cause has a specific reason and no consequence chain.

Failed checks, challenger leftovers and unresolved evidence are flags. The system must not silently discard them or present them as resolved.

## 6. Data contract changes

### Draft additions

```json
{
  "deviations": [
    {
      "parameter": "flow",
      "guideword": "NO",
      "lensesWithNothingNew": ["mechanical"],
      "causes": [
        {
          "cause": "LP-201 fails to start",
          "tags": ["LP-201"],
          "lens": "instrument_control",
          "consequences": []
        }
      ]
    }
  ]
}
```

`lens` is one of `process`, `instrument_control`, `operations`, or `mechanical`.

### Worksheet artifact additions

`step4-worksheet-<nodeId>` stores:

- `mode: "single_multi_lens"`;
- original draft and final draft;
- challenger findings;
- repair dispositions;
- generated warnings and flags;
- timing and model identifiers, if already captured by the model wrapper.

### UI additions

- a small lens label beside each cause;
- a flags panel with source (`check` or `challenger`) and status (`open`, `acknowledged`, `resolved`);
- a Generate button state explaining why generation is unavailable;
- later, a Generate-all action for accepted nodes with bounded concurrency.

Existing row structure and position-based numbering remain compatible.

## 7. API and implementation outline

### Server work

1. Extend `pipeline/step4/prompts.py` schema and drafter prompt with lens fields.
2. Add a challenger schema and prompt.
3. Split `generate()` into clear phases: prepare → draft → challenge → optional repair → checks → persist.
4. Implement deterministic lens, independence and recommendation-gap checks.
5. Extend worksheet persistence for flags and artifact provenance.
6. Add a bounded bulk-generation endpoint or worker path using `map_limit`.

### Suggested module seams

```text
pipeline/step4/generate.py       orchestration and persistence
pipeline/step4/prompts.py        drafter, challenger and repair prompts/schemas
pipeline/step4/checks.py         deterministic draft checks (new)
worksheets.py                    row + flag storage and API responses
```

This is deliberately a Step 4 orchestration change. It does not require changing the compiled P&ID-to-node LangGraph graph.

## 8. User experience

1. Reviewer inspects a node proposal and accepts it.
2. Reviewer selects **Generate worksheet**.
3. UI shows clear progress: drafting → independent challenge → repairing (only if needed) → checks complete.
4. Draft rows appear with lens labels and any warnings/flags.
5. Reviewer edits, acknowledges or resolves flags; the HAZOP team supplies severity/likelihood and signs off outside the agent.

For bulk generation, the UI reports per-node state and never hides a failed or waiting node behind a global “done” status.

## 9. Success metrics and benchmark

Use accepted historical HAZOP reports where available. Run the current one-call baseline and this workflow on the same nodes and deviations.

Measure:

- recall of accepted causes and recommendations, grouped by parameter + guideword;
- invented/unknown tag warnings per node;
- non-independent safeguards found by checks or reviewers;
- percentage of generated causes with an explicit lens;
- reviewer delete/rewrite rate;
- calls, latency and cost per node;
- unresolved flags per node at review time.

### Release gate

Release as default only if it improves cause/recommendation recall without increasing invented-tag warnings beyond an agreed tolerance, and normal node latency remains acceptable for reviewers.

## 10. Why not four specialist agents now?

A council of separate process, controls, operations and mechanical agents can offer stronger independence and explicit provenance. It also requires duplicate merging, disagreement representation, a chair step, more cost and roughly 6–7 calls per node.

This proposal keeps the useful discipline checklist in one drafter, then restores the most important lost property—independent scrutiny—with a fresh challenger call. Move to a council only when benchmark results show that the single multi-lens drafter has a material recall gap that the challenger cannot close.

## 11. Guardrails

1. Agents draft; humans accept nodes, rate risk, sign off and close recommendations.
2. Tags must originate from the drawing inventory, C&E data or supplied study documents; otherwise they are flagged.
3. The loop is bounded: one challenge and at most one repair.
4. Each extra call sends the same drawing/document context to the model provider; data-handling rules apply to every call.
5. “No new cause found” is an explicit result, not permission to skip a lens.
6. Uncertain or unreadable source material remains `UNVERIFIED` rather than inferred as fact.

## 12. Delivery phases

| Phase | Deliverable | Exit condition |
|---|---|---|
| 0 | Baseline benchmark harness | Current draft quality, latency and tag-warning rate are recorded. |
| 1 | Multi-lens drafter + schema | All required deviations show lens coverage. |
| 2 | Challenger, repair and deterministic checks | Findings and unresolved issues are persisted as flags. |
| 3 | Reviewer flags UI + accepted-node gate | Reviewers can see and disposition every flag. |
| 4 | Bounded Generate-all | Multiple accepted nodes complete with visible per-node status. |
| 5 | Council experiment, only if warranted | Benchmark shows enough incremental recall to justify cost/latency. |

## 13. Open decisions

1. What recall improvement justifies the extra challenger call?
2. What maximum wait per node is acceptable for interactive generation?
3. Who can acknowledge versus resolve a safety flag, and must they give a reason?
4. Should an accepted-node gate be enabled immediately or after an adoption period?
5. Which model should draft versus challenge, and can the challenger use a smaller model without reducing useful findings?
