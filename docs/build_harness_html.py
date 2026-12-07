"""Build the harness documentation page from docs/harness.md.

    python docs/build_harness_html.py [out.html]      (default .lavish/harness-docs.html)

The page has two tabs: "Step by step" (the annotated images, one step at a time) and
"Documentation" (harness.md, rendered in the browser). The markdown is embedded verbatim,
so harness.md stays the single source; the images in docs/harness-img/ are copied beside the page.
"""
import json
import shutil
import sys
from pathlib import Path

DOCS = Path(__file__).parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS.parent / '.lavish' / 'harness-docs.html'

STEPS = [
    {'title': 'Prepare the run folder', 'img': '1-inputs.png',
     'what': ['A new folder is made beside the PDF: <code>runs/&lt;variant&gt;-&lt;UTC time&gt;/</code>. It is the agent\'s whole workspace and the record of the run.',
              '<code>input/</code> gets the drawing, its text layer (every text run with an id and exact box), the legend, the node rules and the red scope.',
              'A private Python environment with PyMuPDF is created, and the three kit scripts are copied in.'],
     'run': ['418 text runs in the text layer (blue boxes)', 'No red (new or modified) scope on this sheet'],
     'files': ['input/drawing.pdf', 'input/text_items.json', 'input/legend.md', 'input/node_rules.md', 'input/revised.json', 'kit/', 'TASK.md']},
    {'title': 'Survey and plan the regions', 'img': '2-plan.png',
     'what': ['The main agent renders the whole page and reads the text layer, legend, red scope and node rules.',
              'It splits the sheet into regions, one per major unit, with small overlaps, and finds the notes, title block and any C&amp;E table.',
              'It writes the plan, with each region\'s box in page fractions, to <code>scratch/plan.md</code>.'],
     'run': ['Plan written at 23 s', '5 regions: inlet, pit, tank, slop (P-14), haul (tanker)', 'Notes and title block for the table sub-agent'],
     'files': ['scratch/plan.md', 'scratch/survey.png']},
    {'title': 'Inventory each region in parallel', 'img': '3-region-pit.png', 'img2': '3-agent-pit-over.png',
     'img2caption': 'The pit sub-agent\'s own zoom render (scratch/pit-over.png)',
     'what': ['Every sub-agent starts in one message, so they all run at the same time.',
              'A region sub-agent zooms in with <code>kit/render.py</code>, lists every item, tagged or not, follows each pipe end to end, and drafts a node candidate for its unit.',
              'The table sub-agent transcribes the C&amp;E table, or the interlocks defined in notes, and the title block.'],
     'run': ['6 sub-agents started together at 47 s', 'Pit region: 73 items (coloured by category)', 'Each region wrote a node candidate'],
     'files': ['scratch/regions/&lt;region&gt;.json', 'scratch/&lt;region&gt;-*.png', 'scratch/commands/NNN.ps1']},
    {'title': 'Join the regions', 'img': '4-join.png',
     'what': ['When every sub-agent has returned, the main agent merges the region files into one inventory.',
              'An item seen by two regions is merged (same text anchor, or same untagged symbol at the same place); pipes that cross a region edge are joined.',
              'The inventory is written before any node work, so it is scored even if time runs out.'],
     'run': ['277 items after the join', 'The audit added 19 items the regions missed (signal lines, pump beds, pit drops); none dropped'],
     'files': ['output/entities.json']},
    {'title': 'Check the inventory', 'img': '5-check.png',
     'what': ['<code>kit/check.py</code> fails until every line has a route and connections; it also flags bad anchors, missing fields and tag-like text nobody claimed.',
              'The agent fixes what it reports from the drawing. Inventing connections to silence it is forbidden: the run is scored against a hand-checked key.'],
     'run': ['Scored against the answer key afterwards:', 'Lines 21/21, instruments 21/21, interlocks 13/13, equipment 8/8', 'Connections 23/24: the miss is 6"-SWS-001-A25A at the Collection Pit (red)'],
     'files': ['kit/check.py', 'data/eval/score_step1.py (after the run)']},
    {'title': 'Build and check the nodes', 'img': '6-nodes.png',
     'what': ['With the interlock table in hand, the main agent applies the node rules to the regions\' node candidates: merge, split, move boundaries to isolation points, give the transfer node its suction, assign each interlock to where its final action happens.',
              '<code>kit/check_nodes.py</code> runs the pipeline\'s own Step 7 checks and prints exact facts: control loops, relief devices and what they protect, connectors, duplicate trains.',
              'Every error is fixed from the drawing; every warning is answered in a node\'s justification or the notes.'],
     'run': ['5 nodes; node checks first run at 634 s, final at 718 s', '0 errors, 26 warnings (mostly "no safeguard shown")', 'I-11 (Note 8 tanker earthing) assigned to the tanker node'],
     'files': ['output/interlocks.json', 'output/nodes.json', 'kit/check_nodes.py']},
    {'title': 'Assemble, import and draft worksheets', 'img': '7-worksheet.png',
     'what': ['The harness turns the agent\'s files into <code>step1.json</code>, <code>step1-network.json</code>, <code>sheet.json</code> and <code>step3.json</code> with the pipeline\'s own code, treating the output as untrusted.',
              '<code>hazop-agent import-harness</code> copies them into a new pipeline job; the viewer shows the nodes and step 4 drafts each worksheet.',
              'The example row: no earthing while loading leads to static ignition; ES 09 / I-11 (Note 8) are "credit after verification", so the recommendation is to verify them.'],
     'run': ['Finished in 756 s (12.6 min) for $2.33', '6.7M input tokens, 94% read from cache', 'Worksheet row from a pipeline job on the same drawing; a harness run feeds the same step 4'],
     'files': ['run.json', 'step1.json, sheet.json, step3.json', 'trace/timeline.md']},
]

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>P&amp;ID extraction harness</title>
<script src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"></script>
<style>
  /* Tokens from src/components/HazopWorksheet.css, so the page reads like the viewer. */
  :root {
    color-scheme: light dark;
    --ws-bg: #ffffff; --ws-border: #e2e2e6; --ws-text: #1a1a1f; --ws-muted: #75757e; --ws-subtle: #f6f6f8; --ws-accent: #2563eb;
    --code-bg: #f1f1f4; --ok: #11663a; --ok-bg: #dff3e6;
  }
  @media (prefers-color-scheme: dark) {
    :root { --ws-bg: #17181d; --ws-border: #2b2c33; --ws-text: #f0f0f2; --ws-muted: #9a9aa3; --ws-subtle: #1e1f26; --ws-accent: #3b82f6;
            --code-bg: #23242c; --ok: #86efac; --ok-bg: #133523; }
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body { margin: 0; background: var(--ws-bg); color: var(--ws-text); }
  body { font: 15px/1.6 system-ui, 'Segoe UI', Roboto, sans-serif; }
  header { max-width: 1240px; margin: 0 auto; padding: 28px 20px 0; }
  h1 { font-size: 26px; margin: 0 0 6px; }
  .lede { color: var(--ws-muted); max-width: 820px; margin: 0 0 16px; }
  .facts { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
  .fact { border: 1px solid var(--ws-border); border-radius: 999px; padding: 3px 12px; font-size: 13px; color: var(--ws-muted); }
  .fact b { color: var(--ws-text); }
  .tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--ws-border); }
  .tabs button { border: 0; background: none; color: var(--ws-muted); font: inherit; font-weight: 600; padding: 10px 16px; cursor: pointer;
                 border-bottom: 3px solid transparent; margin-bottom: -1px; }
  .tabs button[aria-selected="true"] { color: var(--ws-accent); border-bottom-color: var(--ws-accent); }
  main { max-width: 1240px; margin: 0 auto; padding: 20px 20px 64px; }
  [role="tabpanel"][hidden] { display: none; }
  code { font-family: ui-monospace, 'Cascadia Code', Consolas, monospace; font-size: 0.88em; background: var(--code-bg); padding: 1px 5px;
         border-radius: 4px; overflow-wrap: anywhere; }
  img { max-width: 100%; height: auto; }
  .flow { border: 1px solid var(--ws-border); border-radius: 10px; background: #fff; padding: 8px; margin-bottom: 20px; }
  .flow img { display: block; width: 100%; }
  /* Step by step */
  .stepper { display: grid; grid-template-columns: 250px minmax(0, 1fr); gap: 20px; align-items: start; }
  .steps { list-style: none; margin: 0; padding: 0; position: sticky; top: 12px; }
  .steps button { display: flex; gap: 10px; align-items: flex-start; width: 100%; text-align: left; border: 1px solid transparent; background: none;
                  color: var(--ws-text); font: inherit; font-size: 14px; padding: 8px 10px; border-radius: 8px; cursor: pointer; }
  .steps button:hover { background: var(--ws-subtle); }
  .steps button[aria-current="step"] { background: var(--ws-subtle); border-color: var(--ws-border); font-weight: 600; }
  .num { flex: none; width: 24px; height: 24px; border-radius: 50%; background: var(--ws-border); color: var(--ws-text); display: grid;
         place-items: center; font-size: 12px; font-weight: 700; }
  [aria-current="step"] .num { background: var(--ws-accent); color: #fff; }
  .panel h2 { font-size: 21px; margin: 0 0 12px; }
  .shot { display: block; border: 1px solid var(--ws-border); border-radius: 8px; overflow: hidden; background: #fff; }
  .shot img { display: block; width: 100%; }
  .cap { font-size: 13px; color: var(--ws-muted); margin: 6px 0 16px; }
  .cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; }
  .card { border: 1px solid var(--ws-border); border-radius: 10px; padding: 14px 16px; min-width: 0; }
  .card h3 { font-size: 12px; letter-spacing: .05em; text-transform: uppercase; color: var(--ws-muted); margin: 0 0 8px; }
  .card ul { margin: 0; padding-left: 18px; }
  .card li { margin-bottom: 6px; }
  .card.run { background: var(--ok-bg); border-color: transparent; }
  .card.run h3 { color: var(--ok); }
  .nav { display: flex; justify-content: space-between; margin-top: 18px; }
  .nav button { border: 1px solid var(--ws-border); background: var(--ws-bg); color: var(--ws-text); font: inherit; padding: 6px 14px;
                border-radius: 8px; cursor: pointer; }
  .nav button:disabled { opacity: .4; cursor: default; }
  .second { margin-top: 16px; }
  /* Documentation */
  .doc { max-width: 920px; }
  .doc h1 { font-size: 26px; } .doc h2 { font-size: 21px; margin-top: 36px; padding-bottom: 6px; border-bottom: 1px solid var(--ws-border); }
  .doc h3 { font-size: 17px; margin-top: 26px; }
  .doc table { border-collapse: collapse; display: block; overflow-x: auto; margin: 12px 0; font-size: 14px; }
  .doc th, .doc td { border: 1px solid var(--ws-border); padding: 6px 10px; text-align: left; vertical-align: top; }
  .doc th { background: var(--ws-subtle); }
  .doc pre { background: var(--code-bg); padding: 12px 14px; border-radius: 8px; overflow-x: auto; }
  .doc pre code { background: none; padding: 0; }
  .doc img { border: 1px solid var(--ws-border); border-radius: 8px; background: #fff; }
  .doc em { color: var(--ws-muted); }
  .doc hr { border: 0; border-top: 1px solid var(--ws-border); margin: 28px 0; }
  @media (max-width: 760px) { .stepper { grid-template-columns: 1fr; } .steps { position: static; } }
</style>
</head>
<body>
<header>
  <h1>P&amp;ID extraction harness</h1>
  <p class="lede">One AI agent reads one P&amp;ID sheet in a sandbox, using parallel sub-agents per region, and writes the item inventory with its
    pipe connections, the interlock table and the HAZOP nodes. The harness turns them into the pipeline's own artifacts, so worksheets
    and the viewer use them directly.</p>
  <div class="facts">
    <span class="fact">Example run: <b>DG-010, B-20261124T080430Z</b></span>
    <span class="fact">Model: <b>gpt-6.2-sol</b></span>
    <span class="fact">Time: <b>12.6 min</b></span>
    <span class="fact">Cost: <b>$2.33</b></span>
    <span class="fact">Items: <b>277</b> · Nodes: <b>5</b></span>
    <span class="fact">Key: <b>every tagged item found, 23/24 connections</b></span>
  </div>
  <div class="tabs" role="tablist">
    <button role="tab" id="tab-steps" aria-controls="steps" aria-selected="true">Step by step</button>
    <button role="tab" id="tab-doc" aria-controls="doc" aria-selected="false">Documentation</button>
  </div>
</header>
<main>
  <section id="steps" role="tabpanel" aria-labelledby="tab-steps">
    <div class="flow"><img src="harness-img/flow.svg" alt="How the harness works: prepare, plan, parallel sub-agents, join, check, nodes, check, assemble, import, worksheets, viewer"></div>
    <div class="stepper">
      <ol class="steps" id="step-list"></ol>
      <div class="panel" id="step-panel" aria-live="polite"></div>
    </div>
  </section>
  <section id="doc" role="tabpanel" aria-labelledby="tab-doc" hidden>
    <article class="doc" id="doc-body"></article>
  </section>
</main>
<script>
const MD = __MD__;
const STEPS = __STEPS__;
// Tabs, remembered in the URL hash so a link can open the documentation directly.
const tabs = [...document.querySelectorAll('[role="tab"]')];
function showTab(id) {
  tabs.forEach(t => { const on = t.getAttribute('aria-controls') === id; t.setAttribute('aria-selected', on);
    document.getElementById(t.getAttribute('aria-controls')).hidden = !on; });
}
tabs.forEach(t => t.addEventListener('click', () => { showTab(t.getAttribute('aria-controls')); history.replaceState(null, '', '#' + t.getAttribute('aria-controls')); }));

// Step by step.
const list = document.getElementById('step-list'), panel = document.getElementById('step-panel');
let current = 0;
function li(items) { return '<ul>' + items.map(x => `<li>${x}</li>`).join('') + '</ul>'; }
function render(i) {
  current = i;
  const s = STEPS[i];
  list.querySelectorAll('button').forEach((b, n) => n === i ? b.setAttribute('aria-current', 'step') : b.removeAttribute('aria-current'));
  panel.innerHTML = `<h2>Step ${i + 1}. ${s.title}</h2>
    <a class="shot" href="harness-img/${s.img}" target="_blank" rel="noopener" title="Open full size"><img src="harness-img/${s.img}" alt="Step ${i + 1}: ${s.title}"></a>
    <p class="cap">Drawn from the run's own files onto its copy of DG-010. Click to open full size.</p>
    <div class="cols">
      <div class="card"><h3>What happens</h3>${li(s.what)}</div>
      <div class="card run"><h3>In this run</h3>${li(s.run)}</div>
      <div class="card"><h3>Files</h3>${li(s.files.map(f => `<code>${f}</code>`))}</div>
    </div>
    ${s.img2 ? `<div class="second"><a class="shot" href="harness-img/${s.img2}" target="_blank" rel="noopener"><img src="harness-img/${s.img2}" alt="${s.img2caption}"></a><p class="cap">${s.img2caption}</p></div>` : ''}
    <div class="nav"><button type="button" id="prev" ${i === 0 ? 'disabled' : ''}>← Previous</button>
      <button type="button" id="next" ${i === STEPS.length - 1 ? 'disabled' : ''}>Next →</button></div>`;
  panel.querySelector('#prev').onclick = () => render(i - 1);
  panel.querySelector('#next').onclick = () => render(i + 1);
}
STEPS.forEach((s, i) => {
  const item = document.createElement('li');
  item.innerHTML = `<button type="button"><span class="num">${i + 1}</span><span>${s.title}</span></button>`;
  item.querySelector('button').onclick = () => render(i);
  list.appendChild(item);
});
render(0);
document.addEventListener('keydown', e => {
  if (document.getElementById('steps').hidden || e.target.closest('input, textarea')) return;
  if (e.key === 'ArrowRight' && current < STEPS.length - 1) render(current + 1);
  if (e.key === 'ArrowLeft' && current > 0) render(current - 1);
});

// Documentation: harness.md rendered here; headings get GitHub-style ids so the contents links work.
const body = document.getElementById('doc-body');
const md = MD;
if (window.marked) {
  body.innerHTML = marked.parse(md);
  body.querySelectorAll('h1, h2, h3').forEach(h => {
    h.id = h.textContent.trim().toLowerCase().replace(/[^\w\s-]/g, '').replace(/\s+/g, '-');
  });
  body.querySelectorAll('a[href^="#"]').forEach(a => a.addEventListener('click', e => {
    const t = document.getElementById(a.getAttribute('href').slice(1));
    if (t) { e.preventDefault(); t.scrollIntoView({behavior: 'smooth'}); }
  }));
} else {
  body.innerHTML = '<pre>' + md.replace(/[&<]/g, c => ({'&': '&amp;', '<': '&lt;'}[c])) + '</pre>';  // offline: show the markdown as text
}
if (location.hash === '#doc') showTab('doc');
</script>
</body>
</html>
"""


def main():
    md = (DOCS / 'harness.md').read_text(encoding='utf-8')
    # JSON strings, with "</" broken so the markdown can never close the <script> it sits in.
    page = PAGE.replace('__MD__', json.dumps(md).replace('</', '<\\/')).replace('__STEPS__', json.dumps(STEPS).replace('</', '<\\/'))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding='utf-8')
    shutil.copytree(DOCS / 'harness-img', OUT.parent / 'harness-img', dirs_exist_ok=True)
    print(f'wrote {OUT} and {OUT.parent / "harness-img"}')


if __name__ == '__main__':
    main()
