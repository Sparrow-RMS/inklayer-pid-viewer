// The pipeline's validation report arrives as chat text (lib/runPipeline.ts formatValidation). This reads it back for display only;
// the text itself is never changed. Every line after a page header becomes a finding, so none is dropped.
export type Severity = 'error' | 'warning' | 'info'
export interface ReportPage { page: number; counts: Record<Severity, number>; findings: { severity: Severity; text: string }[] }

const HEAD = /^Node-rules validation, page (\d+): (\d+) errors?, (\d+) warnings?, (\d+) notes?\.$/
const FINDING = /^• \[(error|warning|info)\] (.*)$/

/** null when the text is not a validation report (the plain-issues fallback, a status line). */
export function parseValidation(text: string): { pages: ReportPage[] } | null {
  const lines = text.split('\n')
  if (lines[0] !== 'Pipeline finished.' || !HEAD.test(lines[1] ?? '')) return null
  const pages: ReportPage[] = []
  for (const line of lines.slice(1)) {
    const head = HEAD.exec(line)
    const found = FINDING.exec(line)
    if (head) pages.push({ page: +head[1], counts: { error: +head[2], warning: +head[3], info: +head[4] }, findings: [] })
    else if (found) pages.at(-1)!.findings.push({ severity: found[1] as Severity, text: found[2] })
    else if (pages.at(-1)!.findings.length) pages.at(-1)!.findings.at(-1)!.text += `\n${line}` // a finding's detail that ran onto a new line
  }
  return { pages }
}
