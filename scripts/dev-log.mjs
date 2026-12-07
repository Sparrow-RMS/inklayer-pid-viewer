import { spawn } from 'node:child_process'
import { appendFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const log = fileURLToPath(new URL('../out.log', import.meta.url))
const vite = fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url))
writeFileSync(log, '')
const child = spawn(process.execPath, [vite, ...process.argv.slice(2)], { stdio: ['inherit', 'pipe', 'pipe'] })

for (const [stream, output] of [[child.stdout, process.stdout], [child.stderr, process.stderr]]) {
  stream.on('data', (chunk) => {
    output.write(chunk)
    appendFileSync(log, chunk)
  })
}

child.on('error', (error) => {
  const message = `Could not start Vite: ${error.message}\n`
  process.stderr.write(message)
  appendFileSync(log, message)
  process.exitCode = 1
})
child.on('exit', (code) => { process.exitCode = code ?? 1 })
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => { child.kill(signal) })
}
