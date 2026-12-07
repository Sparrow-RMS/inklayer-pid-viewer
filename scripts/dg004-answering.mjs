import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { cp, mkdir, mkdtemp, readFile, copyFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'
import { chromium } from 'playwright'
import { createServer } from 'vite'

const repo = fileURLToPath(new URL('../', import.meta.url))
const jobId = 'hw037-350-e-pr-dg-004-rev-b-clean-1-cca3b9742e1b-h20261201t110608z'
const baseline = join(repo, 'data', 'jobs', jobId)
const manifest = JSON.parse(await readFile(join(baseline, 'job.json'), 'utf8'))
const review = JSON.parse(await readFile(join(baseline, 'review.json'), 'utf8'))
assert.equal(Object.keys(review.items).length, 22, 'Expected the 22-item DG-004 baseline')
assert.deepEqual(review.batches, {}, 'Expected no baseline answer batches')
assert.deepEqual(review.cards, {}, 'Expected no baseline cards')
assert.ok(Object.values(review.items).every(item => !item.answer && item.tries === 0),
  'Expected blank baseline answers and zero tries')

const run = await mkdtemp(join(tmpdir(), 'inklayer-dg004-answering-'))
const jobs = join(run, 'jobs')
const replies = join(run, 'recorded-replies')
const pdf = join(run, manifest.fileName)
await mkdir(jobs)
await mkdir(replies)
await cp(baseline, join(jobs, jobId), { recursive: true })
await copyFile(join(baseline, 'source.pdf'), pdf)
console.log('Test drawing:', pdf)
console.log('Review run folder:', run)

if (!process.argv.includes('--prepare-only')) {
  const verify = process.argv.includes('--verify')
  const agentUrl = 'http://127.0.0.1:4102'
  const viteUrl = 'http://127.0.0.1:5184'
  const existingAgent = await fetch(agentUrl + '/agent/health', {
    signal: AbortSignal.timeout(2000),
  }).catch(() => null)
  if (existingAgent) throw new Error('Port 4102 is already serving a request. Close that session before starting another.')
  const agent = spawn(join(repo, 'agent', '.venv', 'Scripts', 'python.exe'),
    ['-m', 'hazop_agent.cli', 'serve', '--port', '4102'], {
      cwd: join(repo, 'agent'),
      stdio: 'inherit',
      env: {
        ...process.env,
        PIPELINE_JOBS_DIR: jobs,
        HAZOP_DB: join(run, 'hazop.sqlite3'),
        REVIEW_REPLAY_DIR: '',
        REVIEW_RECORD_DIR: replies,
      },
    })
  let vite
  let browser
  try {
    const startupError = new Promise((_, reject) => agent.once('error', reject))
    await Promise.race([startupError, waitForAgent(agent, agentUrl)])
    vite = await createServer({
      root: repo,
      cacheDir: join(run, 'vite-cache'),
      server: {
        host: '127.0.0.1',
        port: 5184,
        strictPort: true,
        proxy: { '/agent': { target: agentUrl, changeOrigin: true } },
      },
    })
    await vite.listen()
    browser = await chromium.launch({ channel: 'chrome', headless: verify })
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
    await page.addInitScript(({ pdfJob, jobId }) => {
      localStorage.setItem('harnessJob:' + pdfJob, jobId)
    }, { pdfJob: manifest.pdfJob, jobId })
    const closed = new Promise(resolve => {
      page.once('close', resolve)
      browser.once('disconnected', resolve)
    })
    await page.goto(viteUrl, { waitUntil: 'domcontentloaded', timeout: 120_000 })
    await page.locator('input[type=file]').first().setInputFiles(pdf, { timeout: 60_000 })
    await page.getByRole('region', { name: 'Open questions' }).waitFor({ timeout: 60_000 })
    const response = await fetch(viteUrl + '/agent/jobs/' + jobId + '/review')
    assert.ok(response.ok, 'The isolated review API should be available')
    const state = await response.json()
    assert.equal(state.items.length, 22)
    assert.deepEqual(state.batches, [])
    assert.deepEqual(state.cards, [])
    console.log('DG-004 is ready in Chrome. Opening the drawing made no model calls.')
    if (!verify) await closed
  } finally {
    await browser?.close()
    await vite?.close()
    agent.kill()
  }
}

async function waitForAgent(agent, url) {
  for (let attempt = 0; attempt < 80; attempt++) {
    if (agent.exitCode !== null) throw new Error('The isolated agent exited during startup')
    const response = await fetch(url + '/agent/health').catch(() => null)
    if (response?.ok) return
    await delay(250)
  }
  throw new Error('The isolated agent did not respond on port 4102')
}
