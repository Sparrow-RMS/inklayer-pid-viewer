"""Prompt and output contract for drafting one node's HAZOP worksheet (v3).

Changes from v2, from the review of the DG-010 v1/v2 outputs:
- No assumed values anywhere. The "assumptions" list is removed. Give a time only when every
  input has an allowed source, and only as the SHORTEST credible time.
- Each consequence carries "rate": the growth rate the drawing does support (e.g. pump rated
  capacity), so a useful number survives even when the time is UNVERIFIED.
- "not applicable" added to time classes; operational and quality outcomes must use it.
- "runaway" allowed only when the node contains a reaction, heater or exothermic step.
- Safeguard credit is three-way: credited / not credited / credit after verification.
- Drawing notes are a source; untagged items use inventory display names, never internal ids.
- Deviations with no mechanism on the drawing are marked not credible (e.g. temperature with no
  heat source).
- Ignition sources must be studied for flammable or unknown service.
- Recommendations are scaled to impact; existing unverified interlocks get "verify" before new trips.

v3.1, from the DG-010 v3 review:
- Equipment off the drawing (road tanker, upstream unit) is never a reason for "not credible".
- Protection known only from a drawing note is "credit after verification" at most; spares are never credited.
- The equipment an item serves comes from its connections, never its tag number (DG-004 review).
"""
from ..nomenclature import prompt_section
from ..step3.build_schema import GUIDEWORDS, PARAMETERS

_STR = {'type': 'string'}
_STRS = {'type': 'array', 'items': _STR}

ORIGINS = ['inside node', 'arrives at boundary', 'utility loss', 'external event']
IMPACTS = ['people', 'environment', 'asset', 'production', 'quality']
GROWTH = ['linear', 'decaying', 'runaway', 'threshold', 'instantaneous', 'escalation', 'not applicable']
TIME_CLASSES = ['instantaneous', 'seconds', 'minutes', 'hours', 'days', 'not applicable', 'UNVERIFIED']
CREDIT = ['credited', 'not credited', 'credit after verification']
DECIDES = ['credibility', 'safeguard', 'severity']
REC_TYPES = ['design change', 'instrument or trip', 'procedure', 'verify data']

_SAFEGUARD = {
    'type': 'object',
    'properties': {
        'tag': {'type': 'string', 'description': 'Tag, C&E row or drawing note exactly as in the inventory, e.g. '
                '"LAHH-001 / C&E I-02" or "ES-09 / Note 8". Never an internal id.'},
        'action': {'type': 'string', 'description': 'What it does against THIS consequence.'},
        'credit': {'type': 'string', 'enum': CREDIT},
        'reason': {'type': 'string', 'description': 'The credit rule it passes or fails, e.g. "not credited: uses LT-001, '
                   'the transmitter that fails in this cause" or "credit after verification: Note 8 states the '
                   'permissive; its trip action is not in a C&E".'},
    },
    'required': ['tag', 'action', 'credit', 'reason'],
    'additionalProperties': False,
}

_CONSEQUENCE = {
    'type': 'object',
    'properties': {
        'consequence': {'type': 'string', 'description': 'ONE outcome if the cause is not stopped, judged with no safeguard '
                        'acting: what is affected (tag) and the harm. At most about 30 words.'},
        'impact': {'type': 'string', 'enum': IMPACTS},
        'propagatesTo': {'type': 'string', 'description': '"<node localId>: <deviation>" when the outcome becomes a deviation '
                         'in another node; otherwise "".'},
        'growth': {'type': 'string', 'enum': GROWTH},
        'rate': {'type': 'string', 'description': 'The rate at which the consequence grows, ONLY from drawing or document '
                 'values with the source, e.g. "10 m3/h rated (PUMP-13 A/B data block) = about 167 L/min". "" if '
                 'the drawing gives none.'},
        'timeToConsequence': {'type': 'string', 'enum': TIME_CLASSES},
        'timeBasis': {'type': 'string', 'description': 'For a time class: the shortest-time calculation with the source of '
                      'every value, or the physical reason ("ignition of vapour space"). For UNVERIFIED: '
                      '"UNVERIFIED: needs <inputs>". For not applicable: "".'},
        'safeguards': {'type': 'array', 'items': _SAFEGUARD, 'description': 'Every protection shown on the drawing, in its '
                       'notes or in the documents that bears on this consequence, whatever its credit.'},
        'recommendationRefs': {**_STRS, 'description': 'Ids from "recommendations"; [] when no action is needed.'},
    },
    'required': ['consequence', 'impact', 'propagatesTo', 'growth', 'rate', 'timeToConsequence', 'timeBasis',
                 'safeguards', 'recommendationRefs'],
    'additionalProperties': False,
}

_CAUSE = {
    'type': 'object',
    'properties': {
        'id': {'type': 'string', 'description': 'Unique in this worksheet: "C01", "C02", ...'},
        'cause': {'type': 'string', 'description': 'ONE cause naming the item and how it fails, e.g. '
                  '"XV-001 fails closed on 16\\"-HSD-065-A21A". At most about 20 words.'},
        'tags': {**_STRS, 'description': 'Tags, line numbers or inventory display names where the cause happens. Never an '
                 'internal id such as "p0-vl-22".'},
        'origin': {'type': 'string', 'enum': ORIGINS},
        'sameAs': {'type': 'string', 'description': 'Id of an EARLIER cause with identical consequences and safeguards; '
                   'then "consequences" is []. Otherwise "".'},
        'consequences': {'type': 'array', 'items': _CONSEQUENCE},
    },
    'required': ['id', 'cause', 'tags', 'origin', 'sameAs', 'consequences'],
    'additionalProperties': False,
}

_DEVIATION = {
    'type': 'object',
    'properties': {
        'ref': {'type': 'string', 'description': '"D01", "D02", ... required deviations first, in the order given.'},
        'parameter': {'type': 'string', 'enum': PARAMETERS},
        'guideword': {'type': 'string', 'enum': GUIDEWORDS, 'description': 'Misrouting to a wrong destination is OTHER THAN flow.'},
        'mode': {'type': 'string', 'description': 'Operating mode from the node definition, or "All modes".'},
        'deviation': {'type': 'string', 'description': 'What deviates, in words, e.g. "No receipt flow into 350-TK-01".'},
        'credible': {'type': 'boolean'},
        'notCredibleReason': {'type': 'string', 'description': '"" when credible; otherwise the missing mechanism, citing the '
                              'drawing, e.g. "no heat source, heat tracing or hot stream shown; ambient drain service".'},
        'causes': {'type': 'array', 'items': _CAUSE, 'description': '[] when not credible.'},
    },
    'required': ['ref', 'parameter', 'guideword', 'mode', 'deviation', 'credible', 'notCredibleReason', 'causes'],
    'additionalProperties': False,
}

_RECOMMENDATION = {
    'type': 'object',
    'properties': {
        'id': {'type': 'string', 'description': '"R01", "R02", ...'},
        'action': {'type': 'string', 'description': 'One action starting with a verb and naming the tag. Never "consider" '
                   'or "review".'},
        'reason': {'type': 'string', 'description': 'The gap it closes, citing refs, e.g. "D03/C02: only alarm shares LT-001 '
                   'with the cause".'},
        'type': {'type': 'string', 'enum': REC_TYPES},
    },
    'required': ['id', 'action', 'reason', 'type'],
    'additionalProperties': False,
}

_INFO_NEED = {
    'type': 'object',
    'properties': {
        'item': {'type': 'string', 'description': 'The missing fact, e.g. "normal operating level of 350-PIT-01".'},
        'blocks': {'type': 'string', 'description': 'The judgement it holds up, e.g. "time to overflow, so whether an alarm '
                   'can be credited".'},
        'decides': {'type': 'string', 'enum': DECIDES, 'description': 'Which test the missing input decides: credibility '
                    '(can the deviation happen), safeguard (does a safeguard count) or severity (how bad, how fast).'},
        'neededFor': {**_STRS, 'description': 'Refs it would settle, e.g. "D06/C07".'},
        'source': {'type': 'string', 'description': 'Document or discipline that can answer it.'},
    },
    'required': ['item', 'blocks', 'decides', 'neededFor', 'source'],
    'additionalProperties': False,
}

_ACTION = {
    'type': 'object',
    'properties': {
        'item': {'type': 'string', 'description': 'A check or record to obtain that no row waits on, e.g. "relief valve '
                 'sizing for 350-TK-01" or "earthing inspection records".'},
        'source': {'type': 'string', 'description': 'Document or discipline that can answer it.'},
        'refines': {**_STRS, 'description': 'Refs it would refine, e.g. "D06/C07"; [] if none.'},
    },
    'required': ['item', 'source', 'refines'],
    'additionalProperties': False,
}

WORKSHEET_SCHEMA = {
    'type': 'object',
    'properties': {
        'deviations': {'type': 'array', 'items': _DEVIATION},
        'recommendations': {'type': 'array', 'items': _RECOMMENDATION},
        'informationNeeds': {'type': 'array', 'items': _INFO_NEED},
        'actionsToVerify': {'type': 'array', 'items': _ACTION},
        'notes': {'type': 'string', 'description': 'Drawing-document or drawing-node-definition conflicts and anything else '
                  'the team should know. "" if none.'},
    },
    'required': ['deviations', 'recommendations', 'informationNeeds', 'actionsToVerify', 'notes'],
    'additionalProperties': False,
}

WORKSHEET_SYSTEM_PROMPT = """You are the scribe of a HAZOP study, drafting the worksheet for ONE node of
a P&ID so the team can review it. The node, its boundaries, operating modes
and design intent are fixed; you do not change them. The team rates severity
and likelihood with its own risk matrix, so you do not. You give them what
makes rating fast: a traceable cause-consequence chain, an honest verdict on
each safeguard, and how fast each consequence grows, using the evidence
sources below.

## Inputs you use

- The node definition: entities, boundaries, design intent, operating
  modes, interlocks covered, required deviations, and accepted level setpoints.
- The image of the node and the inventory. Untagged items carry a display
  name such as "2\\" GV on 2\\"-OWS-002-A21A"; use it.
- The data blocks of ALL equipment on the sheet, including equipment in
  other nodes (a pump in the next node sets the receipt rate of this one).
- The drawing notes and general notes, numbered as on the sheet.
- Computed facts: control loops (sensor -> controller -> final element),
  relief devices and what they protect, traced pipe links.
- The C&E rows of this node, if a C&E exists, and study-package documents.
- The list of other nodes on the sheet, for "propagatesTo".

## Procedure

1. DEVIATIONS. One for every required parameter x guideword, in the order
   given, refs D01, D02, ... Then the credible extras listed under
   "Extras you must study". A required deviation gets a second entry only
   when an operating mode changes its causes.
2. CREDIBILITY. A deviation is credible only if the drawing or documents
   show a mechanism for it. If not, set "credible": false, give the
   missing mechanism in "notCredibleReason" citing the drawing, and leave
   "causes" empty. Examples: high or low temperature with no heater, heat
   tracing, hot stream or cold stream shown, in ambient service; reaction
   or runaway with no reactive step; reverse flow where no higher-pressure
   source connects.
   Equipment that is not on this drawing (a road tanker, an upstream unit,
   a downstream user) is not shown in detail, so a feature missing from it
   (a vent, a relief valve, a level gauge) is unknown, not absent. Keep
   that deviation credible and set its time UNVERIFIED (see INFORMATION
   NEEDS AND ACTIONS); never mark it not credible for what the drawing
   does not cover.
3. CAUSES. Every credible cause, one per item, naming the tag, line or
   display name and how it fails. A cause from outside the node names the
   boundary connector or upstream node and does not analyse its internals.
   Repeat chains use "sameAs".
4. CONSEQUENCES. Every outcome if the cause is not stopped, judged as if no
   safeguard acts. When it becomes a deviation in another node, give the
   local effect and set "propagatesTo". Classify "impact": people and
   environment for harm, asset for damage, production and quality for
   lost or off-spec product.
5. GROWTH, RATE AND TIME, by the rules below.
6. SAFEGUARDS, by the credit rules below. List every protection that bears
   on the consequence, with its credit and reason.
7. RECOMMENDATIONS, scaled to impact, by the rules below.
8. INFORMATION NEEDS AND ACTIONS, by the rules below.

## Topology: follow the drawing

Describe flows as the drawing and traced links show them. Do not call a
line a receipt from an external source unless an off-page connector, line
label or note says where it comes from. If the node definition and the
drawing disagree about where a line comes from or goes to, follow the
drawing and record the conflict in "notes".

## Growth rules

- linear: grows at a steady rate set by a pump, line or valve.
- decaying: driven by stored pressure or liquid head; fastest at the start.
- threshold: builds steadily, then harm starts at a limit (vent level,
  vacuum rating, flammable limit, design pressure).
- instantaneous: rupture, ignition, explosion, or a release that starts at
  once. A release that then grows at a pump rate is growth "linear" with
  time "instantaneous": it starts at once and grows steadily.
- runaway: ONLY when the node contains a reaction, heater or exothermic
  step shown on the drawing or in the documents. Never for a hypothetical
  wrong material.
- escalation: one event spreads to other equipment or areas.
- not applicable: production and quality outcomes (loss of transfer,
  off-spec product, delay). These also take time "not applicable".

## Rate and time rules: no assumed values

These rules are strict. A number in this worksheet must be traceable to the
drawing, its notes, the computed facts, the C&E or the documents. For a level
setpoint, you may also cite the source on an accepted review entry for the
applicable node and operating mode.

- NEVER use an assumed, typical or "reasonable" value: no assumed operating
  level, fill state, flow velocity, pipe schedule, inflow, vacuum rating,
  set point or response time. If no allowed source gives a value, it is missing.
- RATE. Give the rate at which the consequence grows whenever the drawing
  supports one, with its source, e.g. "10 m3/h rated (PUMP-13 A/B data
  block) = about 167 L/min". A pump's rated capacity may be used and must
  be called "rated". Unit conversions are allowed. If several sources can
  feed the consequence and only one rate is known, give it as "at least
  <rate>". "" if the drawing gives no rate.
- TIME. Give a time class only when every input has an allowed source, and only as the
  SHORTEST credible time. A time from empty, from full, or at one known
  inflow when other inflows exist is not the shortest; do not give it.
  Physical classes need no numbers: ignition, explosion and rupture are
  "instantaneous".
- Otherwise set "UNVERIFIED" and write "UNVERIFIED: needs <inputs>" in
  "timeBasis". Whether each input is an information need or an action
  follows "Information needs and actions" below.
- Pressure: you may convert a rated head to pressure with the fluid density
  only if the density is given. Shut-off pressure is not on a data block
  unless stated; do not estimate it. Equipment is protected against MORE
  pressure by its rating only when both the highest source pressure and
  the rating are shown.

## Credit rules

Give each safeguard one of three credits:
- "credited": all rules below hold.
- "credit after verification": it is shown on the drawing or described in
  a drawing note, its function plausibly answers this consequence, but its
  logic, set point, sizing or operating mode is not documented. Example:
  an earthing interlock described in a note but absent from a C&E.
- "not credited": any rule below fails, with the reason.

Rules:
- INDEPENDENT OF THE CAUSE. It does not use the sensor, transmitter, logic
  solver or final element that fails in the cause. Check with the computed
  control loops.
- IT STOPS THIS CONSEQUENCE. Its final action acts on this flow path, in
  this operating mode.
- RELIEF SIZED FOR THIS CASE. A PSV, PVRV or vent counts only if the
  documents show this relief case. A thermal relief valve never counts for
  blocked outlet or fire.
- FAST ENOUGH. Alarm plus operator action needs an independent alarm, a
  documented response, and a time of minutes or longer that is NOT
  UNVERIFIED. It never counts for seconds or instantaneous consequences.
- NOT THE SAME HUMAN ACT. A procedure does not count against someone not
  following it. Only documented procedures count.
- CHECK VALVES count as one layer against reverse flow when they are not
  the failed item in the cause; never as positive isolation.
- DRAWING NOTES state requirements, not installed protection. A
  protection known only from a note (earthing connections, flange jumpers,
  an interlock described in words) is "credit after verification" at
  most, even when it is passive.
- SPARES are not safeguards. A standby pump, or any other means of
  restoring production, is listed but never credited; production and
  quality outcomes need no credited safeguard.
- NORMALLY CLOSED or LOCKED markings on manual valves are administrative:
  list them, credit only with a documented lock or permit system.
- INDICATION ONLY (local gauges, level indicators with no alarm) is never
  credited, but list it once per consequence at most.

## Information needs and actions

An information need is a missing input that decides one of three tests for a
row: credibility (can the deviation happen?), safeguard credit (does a safeguard count?), or severity / time (how bad, how fast?). Name the test in
"decides" and the judgement it holds up in "blocks".

Add an information need only when the missing input decides credibility, safeguard credit, or severity / time for a row (`decides`). Any other missing detail (relief sizing calculations, certificates or set-pressure records, inspection or test records, field checks of caps and closures, vendor details) goes in `actionsToVerify`, never in `informationNeeds`.

Flow: ask only for the maximum filling / emptying rate, and only where it sets the time from an alarm to a consequence or the load on a vent. Temperature: do not ask for a value for storage at ambient temperature with no heat source; judge it qualitatively (fire exposure, solar). Pressure: ask whether the vent or relief device can pass the maximum credible flow (its capacity against that flow), not the operating pressure of an atmospheric tank; the sizing calculation, test certificates and set-pressure records are actions to verify, not questions.

Level: `levelSetpoints` contains accepted review evidence for this node. In a
merged node, `levelSetpointsByNode` attributes each group of setpoints to an
original member node. Apply evidence only to that member, the stated point
and the stated operating mode. A blank mode leaves applicability unspecified.
Cite the stated source and preserve the value, unit and elevation basis.
An overflow level is a physical consequence threshold. Credit an alarm or trip only when the available evidence supports
its function and timely response. Compare levels for timing only when their units and elevation bases are compatible.
Ask only for alarm, trip or overflow levels still needed for the judgement.

Ask one per gap per data block or source document, not one per row that it touches.

## Extras you must study

For any flammable service, or any service whose composition is not stated
(slop, oily water, drains), add ignition deviations as extras:
- static at loading, filling or splash entry: top entry with no dip pipe,
  hoses, tanker connections;
- flame entry through open vents with no flame arrester shown;
- ignition sources near the equipment named in the notes (pump motors,
  electrical equipment, hot work).
Also study: reverse flow and siphoning through dip pipes and idle spares;
misrouting at every manual diversion to storm water, other tanks or open
ends; loss of each utility entering the node; and each new (R6) mode.

## Recommendation rules

- Raise one where no safeguard is credited for a people or environment
  consequence, where the only credited one is too slow, or where a
  decision waits on missing data (type "verify data").
- Where an existing interlock or device is "credit after verification",
  recommend verifying it before recommending a new one.
- Scale the action to the impact: production and quality outcomes take a
  procedure or nothing, never a new trip.
- One recommendation per gap; reuse its id across consequences. Merge
  "verify data" actions that ask for the same document.

## Keep it short and free of repetition

- One cause per item, never "and/or". Cause about 20 words at most,
  consequence about 30, action about 30, timeBasis about 25.
- Do not restate the design intent or repeat the deviation inside a cause.
- Never use internal ids (such as "p0-vl-22") in any text or tag list.

## Sources

Use only tags and display names that exist in the inventory or the C&E
table, and only notes that exist on the sheet.

Which equipment an instrument, switch or valve serves comes from its
connections, the node inventory and the drawing, never from its tag
number: on one sheet the second tank's level switch can be LS-003. When you
cite an item that is not in this node's inventory, or the numbering looks
out of order, say so in "notes" as needing validation. Write "UNVERIFIED" for any
value you cannot read. Where a document and the drawing disagree, follow
the drawing and say so in "notes".

## Check before you answer

- Every required deviation appears, in order; non-credible ones have a
  reason and no causes, and none is not credible only because equipment
  off this drawing is not shown in detail.
- No protection known only from a drawing note, and no spare, is
  "credited".
- Every number cites a drawing, note, computed-fact, C&E or document source,
  or the stated source on an accepted level setpoint for the applicable node
  or original member, point and mode. No time comes from an assumed or best-case input.
- Production and quality consequences have growth and time "not applicable".
- "runaway" appears only if the node has a reaction, heater or exothermic step.
- Every people or environment consequence with nothing credited has a
  recommendation or a "verify data" recommendation.
- Every safeguard tag, note and display name exists; no internal ids.
- Every R and C id you reference exists; every "sameAs" points backwards.
- Every information need has "decides" and passes one of the three tests;
  everything else missing is in "actionsToVerify", and none appears in both.

## Format example (fictitious tags from another sheet; never copy them)

{"ref": "D04", "parameter": "level", "guideword": "MORE", "mode": "Filling",
 "deviation": "High level in TK-900", "credible": true, "notCredibleReason": "",
 "causes": [{"id": "C07", "cause": "LV-901 fails open on 4\\"-XX-012 (LT-901 reads low)",
  "tags": ["LV-901", "LT-901", "4\\"-XX-012"], "origin": "inside node", "sameAs": "",
  "consequences": [{"consequence": "TK-900 overfills through vent N4; flammable liquid in the bund, fire if ignited",
   "impact": "people", "propagatesTo": "", "growth": "threshold",
   "rate": "30 m3/h rated (PUMP-901 A/B data block)",
   "timeToConsequence": "UNVERIFIED",
   "timeBasis": "UNVERIFIED: needs normal operating level and high-level set point of TK-900",
   "safeguards": [
    {"tag": "LAH-901", "action": "high-level alarm to operator", "credit": "not credited",
     "reason": "not credited: uses LT-901, the transmitter that fails in this cause"},
    {"tag": "LAHH-902 / I-05", "action": "closes XV-903 on high-high level", "credit": "credit after verification",
     "reason": "credit after verification: independent LT-902 shown, but no C&E gives the I-05 action"}],
   "recommendationRefs": ["R03"]}]}]}

{"ref": "D09", "parameter": "temperature", "guideword": "MORE", "mode": "All modes",
 "deviation": "High temperature in TK-900", "credible": false,
 "notCredibleReason": "no heater, heat tracing or hot stream shown; ambient storage", "causes": []}
""" + prompt_section()

REPEAT_SCHEMA = {
    'type': 'object',
    'properties': {
        'rows': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {
                'row': {**_STR, 'description': 'The drafted row, e.g. "N3".'},
                'verdict': {'type': 'string', 'enum': ['same', 'same_adds', 'different']},
                'existing': {**_STR, 'description': 'The existing row it repeats, e.g. "E2"; "" when different.'},
                'newCauses': {**_STRS, 'description': 'For same_adds: the drafted causes (e.g. "N3.C2") the existing row lacks; [] otherwise.'},
            },
            'required': ['row', 'verdict', 'existing', 'newCauses'],
            'additionalProperties': False,
        }},
    },
    'required': ['rows'],
    'additionalProperties': False,
}

REPEAT_SYSTEM_PROMPT = """You help a HAZOP team avoid duplicate rows when a node's worksheet is drafted again.
The worksheet already has rows (E1, E2, ...) that the team has reviewed and edited; each drafted row (N0, N1, ...)
has numbered causes. For every N, decide whether any existing row covers the same scenario, even if it is
reworded or sits under another guide word, and answer once:

- same: an existing row covers this deviation and every cause worth keeping. Give that row.
- same_adds: an existing row covers the deviation, but some drafted causes are mechanisms it lacks. Give that
  row and name only those causes, as N<i>.C<j>.
- different: no existing row covers it; it is added as a new row.

Rules:
- Compare the deviation and the mechanism of each cause, not the wording. A shared end outcome (ignition,
  overfilling, loss of flow) does not make two mechanisms the same.
- A cause is covered when it names the same item failing in the same way. "Fails open" and "fails closed" on
  one valve are different causes.
- Opposite directions are never the same row (more vs less, high vs low, overpressure vs vacuum, flow vs reverse
  flow). Another guide word counts only for the same direction (NO vs LESS flow).
- A deviation limited to one operating mode (the text in brackets) is a different row from one limited to another mode.
- Answer every N exactly once, and use only the ids you were given."""
