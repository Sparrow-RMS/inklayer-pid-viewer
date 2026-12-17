// Turns the Playwright JSON report into .lavish/hand-test-results.json: { "93": "pass", ... }.
import { readFileSync, writeFileSync, readdirSync, existsSync } from 'node:fs'
const raw = JSON.parse(readFileSync('.lavish/hand-test-results.raw.json', 'utf8'))
const out = {}, shots = {}
const files = existsSync('.lavish/shots') ? readdirSync('.lavish/shots') : []
const walk = (s) => { (s.specs || []).forEach((sp) => {
  const m = sp.title.match(/^cases? ([\d ,andto]+):/); if (!m) return
  const slug = (m[1].match(/\d+/g)).join('-')
  const mine = files.filter((f) => f.startsWith(slug + '-') && /-\d+\.png$/.test(f)).map((f) => 'shots/' + f)
  const status = sp.tests[0].results.at(-1).status === 'passed' ? 'pass' : 'fail'
  const nums = m[1].match(/\d+/g).map(Number)
  if (/ to /.test(m[1])) for (let n = nums[0]; n <= nums[1]; n++) { out[n] = status; if (mine.length) shots[n] = mine }
  else nums.forEach((n) => { out[n] = status; if (mine.length) shots[n] = mine })
}); (s.suites || []).forEach(walk) }
raw.suites.forEach(walk)
writeFileSync('.lavish/hand-test-results.json', JSON.stringify({ ranAt: new Date().toISOString(), cases: out, shots }, null, 1))
console.log(out)
