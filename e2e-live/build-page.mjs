// Builds .lavish/live-test-results.html from the Playwright JSON report and .lavish/shots/.
import { readFileSync, writeFileSync, readdirSync, existsSync } from 'node:fs'
const raw = JSON.parse(readFileSync('.lavish/hand-test-results.raw.json', 'utf8'))
const files = existsSync('.lavish/shots') ? readdirSync('.lavish/shots') : []
const slugOf = (t) => (t.match(/^(?:cases? )?([\d ,andto]+):/)?.[1].match(/\d+/g) ?? [t.replace(/\W+/g, '-').slice(0, 30)]).join('-')
const status = {}, secs = {}
const walk = (s) => { (s.specs || []).forEach((sp) => { const r = sp.tests[0].results.at(-1); status[slugOf(sp.title)] = r.status === 'passed' ? 'pass' : 'fail'; secs[slugOf(sp.title)] = (r.duration / 1000).toFixed(1) }); (s.suites || []).forEach(walk) }
raw.suites.forEach(walk)

const T = [
 ['93', 'API keys: default', ['Operator console, Organisations, row menu, API keys', 'Look at "Accept the shared app key"'], 'Switch is on; text says to make a key before switching it off; no keys listed.'],
 ['94', 'API keys: cannot switch the shared key off without a key', ['In the same dialog, check the switch'], 'The switch is disabled.'],
 ['95', 'API keys: make a key', ['Type "ERP test" in New key name', 'Press Make key'], 'The key starts with inkl_ and a Copy key button shows; the list shows the name and only the first characters.'],
 ['96', 'API keys: shown once', ['Reload the console', 'Reopen the dialog'], 'The full key is not shown again.'],
 ['97-103', 'API keys: own key works; Last used', ['Call /agent/auth/me with the key and A-admin\'s session', 'Reopen the dialog'], 'Shows A-admin; Last used is today.'],
 ['98', 'API keys: other organisation', ['Call /agent/auth/me with A\'s key and B-admin\'s session'], '401 "missing or invalid API key", without naming Org A.'],
 ['102', 'API keys: not for the console', ['Call /agent/operator/tenants with A\'s key and an operator session'], 'Refused.'],
 ['99', 'API keys: shared key off', ['Switch the shared key off for A (confirm)', 'Use A-admin\'s old session', 'Try to sign in as A-admin', 'Use B-admin\'s session'], 'A-admin refused, sign-in names the organisation\'s own API key, Org B works.'],
 ['100', 'API keys: last key', ['With the shared key off, Revoke the only key (confirm)'], 'Refused; the key stays.'],
 ['101', 'API keys: revoke', ['Switch the shared key back on', 'Revoke the key (confirm)', 'Call /agent/auth/me with the revoked key'], 'Viewer works again; the revoked key gets 401.'],
 ['50', 'Bad upload', ['POST /agent/run with the text "not a pdf"', 'GET /agent/runs'], '"request body must be a PDF"; nothing queued.'],
 ['89-90', 'Billing: CSV and another month', ['Open Billing', 'Press CSV', 'Pick 2026-11'], 'A .csv downloads; the other month loads with no error.'],
 ['112', 'Two operators, one organisation', ['Operator 1 and Operator 2 both open the seats dialog for Org B', 'Operator 1 saves 7, Operator 2 saves 9', 'Reload'], 'The list shows 9: the last save wins.'],
 ['48', 'Reopen a finished drawing', ['Send the drawing\'s PDF to /agent/run', 'Open it from the recent list in the viewer'], 'Replays at once (cached), no "Queued" message, nodes show.'],
 ['51', 'Run rights', ['As member and viewer POST /agent/run', 'As member, look at Run HAZOP pipeline'], '403 for both; the button is disabled with the "Viewers/Members can\'t do this" tooltip.'],
 ['72', 'Worksheet edits are saved', ['Open node 1 worksheet, Add deviation, type text', 'Reload and check', 'Change the text, reload', 'Delete the row, reload'], 'Each change is still there after the reload.'],
 ['73-74', 'Two users on one worksheet', ['Admin adds a row and saves', 'Member reloads and adds a row', 'Both reload', 'Both edit the admin\'s row at once, both reload'], 'Both rows kept; for the same row the last save wins on both pages.'],
 ['75', 'Excel export', ['Open the worksheet', 'Press Export XLSX', 'Read the file'], 'A .xlsx downloads and contains the on-screen text.'],
 ['76', 'Comments', ['Admin Ctrl-clicks a row, Comment, Post', 'Member opens the pin, replies, resolves', 'Admin reloads, Show resolved'], 'Thread, reply and resolved state are kept.'],
 ['77', 'Study package', ['Open Study package', 'Attach a PDF', 'Reload and reopen'], 'The document is listed before and after the reload.'],
 ['80-83', 'Chat history and reopening', ['Send a chat message', 'Reload, Back to the upload page, open the drawing from the recent list'], 'The message, 4 node cards and the worksheet row are all back.'],
 ['91', 'Nothing about cost in the client app', ['Read the text of the viewer, a worksheet and Team'], 'No cost, token, price or contract wording.'],
 ['69-64', 'Run limit 0', ['Operator sets HAZOP runs to 0 for the organisation', 'Start a fresh run', 'Reopen the finished drawing'], 'Fresh run refused with the contract message and no numbers; the finished drawing opens.'],
 ['68', 'Clear the limit', ['Operator empties HAZOP runs', 'Start a fresh run'], 'List shows the infinity sign; the run is no longer refused for the limit.'],
 ['88-86', 'Billing: no cost for reopening, six months', ['Open Billing, find the organisation', 'Open its six-month history'], 'Six months listed; this month shows $0.00.'],
 ['59-60', 'Cancel a queued run; queue privacy', ['Start three fresh runs in Org A (one slot)', 'DELETE a queued run', 'GET /agent/runs as Org B'], 'Cancel returns 204; Org B\'s list is empty.'],
 ['52-55', 'Queue with one slot', ['Org A starts X, then Y twice, then Z; Org B starts W', 'Read both queues', 'Watch the start order'], 'B waits; A\'s queue counts runs ahead; the same drawing twice is one run; W starts before Z.'],
 ['finding-worksheet-banner', 'Finding: worksheet in a 720px window', ['Open a worksheet in a 1280x720 window', 'Press Add deviation'], 'Screenshot only: the rows sit below the node context and a bottom banner overlaps; clicks on the new row were blocked until the window was taller.'],
 ['finding-an-edit-started-while', 'Finding: stale page edits the wrong row', ['Admin adds "Race admin row"', 'Member\'s old page adds a row and types at once', 'Both reload'], 'Expected both rows; the admin\'s row text is lost on most runs.'],
]
const esc = (s) => s.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))
const cards = T.map(([slug, title, steps, expect]) => {
  const st = status[slug] ?? 'none'
  const shots = files.filter((f) => f.startsWith(slug + '-') && /-\d+\.png$/.test(f) || f === slug + '.png' || (slug === 'finding-worksheet-banner' && f === 'finding-worksheet-banner.png') || (slug === '95' && false))
  const extra = slug === '96' ? ['finding-keys-dialog.png'] : []
  const all = [...new Set([...shots, ...extra])]
  const badge = st === 'pass' ? 'badge-success' : st === 'fail' ? 'badge-error' : 'badge-ghost'
  const nums = slug.startsWith('finding') ? 'finding' : 'case ' + slug.replace(/-/g, ', ')
  return `<article class="card bg-base-200 shadow-sm"><div class="card-body gap-3">
  <div class="flex flex-wrap items-center gap-2"><span class="badge ${badge}">${st}</span><span class="badge badge-soft">${nums}</span><h3 class="font-semibold text-lg">${esc(title)}</h3><span class="text-xs opacity-60 ml-auto">${secs[slug] ?? '-'}s</span></div>
  <div class="grid md:grid-cols-2 gap-4"><div class="space-y-2"><ol class="list-decimal ml-5 text-sm space-y-1">${steps.map((x) => `<li>${esc(x)}</li>`).join('')}</ol><p class="text-sm"><strong>Expected:</strong> ${esc(expect)}</p></div>
  <div class="flex flex-wrap gap-2">${all.length ? all.map((f) => `<a href="shots/${f}" target="_blank"><img loading="lazy" src="shots/${f}" alt="${esc(title)}" class="rounded border border-base-300 max-h-48"></a>`).join('') : '<span class="text-sm opacity-60">No screen: checked through the API.</span>'}</div></div></div></article>`
}).join('\n')
const pass = Object.values(status).filter((s) => s === 'pass').length, total = Object.keys(status).length
writeFileSync('.lavish/live-test-results.html', `<!doctype html>
<html lang="en" data-theme="luxury" data-lavish-annotate="on"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Live test results, case by case</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/daisyui@5.5.19/daisyui.css"><link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/daisyui@5.5.19/themes.css">
<script src="https://cdn.jsdelivr.net/npm/@tailwindcss/browser@4.2.4/dist/index.global.js"></script>
<style>*,*::before,*::after{box-sizing:border-box}:where(.grid,.flex)>*{min-width:0}:where(p,h1,h3,li,.badge){overflow-wrap:anywhere}</style></head>
<body class="bg-base-100 text-base-content"><main class="max-w-6xl mx-auto p-6 space-y-6">
<header class="space-y-2"><div class="flex flex-wrap gap-2"><span class="badge badge-primary">${pass} of ${total} pass</span><span class="badge badge-soft">run ${new Date(raw.stats.startTime).toISOString().slice(0, 16).replace('T', ' ')} UTC</span><span class="badge badge-soft">agent :4092, viewer :5193, no billed calls</span></div>
<h1 class="text-3xl font-bold">Live test results, one card per test</h1><p>Each card has the steps the test followed, what it expected, and the screen at the end of the test. Click an image to enlarge. Cases that only call the API have no screen.</p></header>
${cards}
</main></body></html>`)
console.log(`${pass}/${total}`)
