import { useState } from 'react'
import { Accordion, Button, Card, Icon } from '../design'
import { plural } from '../lib/reasoningTimeline'
import { parseValidation, type Severity } from '../lib/validationReport'

const LABEL: Record<Severity, [one: string, many: string]> = { error: ['error', 'errors'], warning: ['warning', 'warnings'], info: ['note', 'notes'] }

/** The pipeline's validation text as one card: a summary line, then each page's findings by severity (collapsed, except errors). Copy takes the whole text. */
export default function ValidationReport({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  const report = parseValidation(text)
  if (!report) return null
  const sum = (s: Severity) => report.pages.reduce((n, p) => n + p.counts[s], 0)
  const copy = () => {
    void navigator.clipboard?.writeText(text.replace(/^Pipeline finished\.\n/, '')).then(() => { setCopied(true); window.setTimeout(() => setCopied(false), 2000) })
  }
  return (
    <>
      <p className="vr-lead">Pipeline finished.</p>
      <Card variant="chat" className="vr" aria-label="Validation report">
        <div className="vr-head">
          <span className="vr-sum"><Icon name="shield-ok" />Node-rule checks: {plural(sum('error'), 'error')}, {plural(sum('warning'), 'warning')}{sum('info') > 0 && `, ${plural(sum('info'), 'note')}`}</span>
          <Button size="sm" icon={copied ? 'check' : undefined} onClick={copy}>{copied ? 'Copied' : 'Copy'}</Button>
        </div>
        {report.pages.map((p) => (
          <div key={p.page} className="vr-page">
            {report.pages.length > 1 && <b className="vr-pagename">Page {p.page}</b>}
            {(['error', 'warning', 'info'] as const).map((s) => {
              const items = p.findings.filter((f) => f.severity === s)
              if (!items.length) return null
              return (
                <Accordion key={s} defaultOpen={s === 'error'} className={`vr-group vr-group--${s}`} title={`${items.length} ${LABEL[s][items.length === 1 ? 0 : 1]}`}>
                  <ul className="vr-list">{items.map((f, i) => <li key={i}>{f.text}</li>)}</ul>
                </Accordion>
              )
            })}
          </div>
        ))}
      </Card>
    </>
  )
}
