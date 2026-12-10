import { parameterRank, type Cause, type Consequence, type Deviation, type ItemKind } from '../../lib/hazopApi'

/** Deviations in the order the worksheet shows them: grouped by parameter. */
export function ordered(deviations: Deviation[]) {
  return [...deviations].sort((a, b) => parameterRank(a.parameter) - parameterRank(b.parameter) || a.position - b.position)
}

/** One table row per consequence (or per cause / deviation that has none yet). */
export interface Row {
  dev: Deviation
  devNo: string
  devSpan: number // 0 = covered by a row above
  cause: Cause | null
  causeNo: string
  causeSpan: number
  cons: Consequence | null
  consNo: string
}

export function layout(deviations: Deviation[]): Row[] {
  const rows: Row[] = []
  ordered(deviations).forEach((dev, i) => {
    const devNo = `${i + 1}`
    const start = rows.length
    const causes = dev.causes.length ? dev.causes : [null]
    causes.forEach((cause, j) => {
      const causeNo = cause ? `${devNo}.${j + 1}` : ''
      const conses = cause?.consequences.length ? cause.consequences : [null]
      conses.forEach((cons, k) => {
        rows.push({ dev, devNo, devSpan: 0, cause, causeNo, causeSpan: k === 0 ? conses.length : 0, cons, consNo: cons ? `${causeNo}.${k + 1}` : '' })
      })
    })
    rows[start].devSpan = rows.length - start
  })
  return rows
}

/** The deviations without one item (and what is under it): what the table shows while a delete waits for its Undo. */
export function without(deviations: Deviation[], kind: ItemKind, id: string): Deviation[] {
  if (kind === 'deviations') return deviations.filter((d) => d.id !== id)
  return deviations.map((d) => ({
    ...d,
    causes: d.causes
      .filter((c) => kind !== 'causes' || c.id !== id)
      .map((c) => ({
        ...c,
        consequences: c.consequences
          .filter((q) => kind !== 'consequences' || q.id !== id)
          .map((q) => ({
            ...q,
            safeguards: kind === 'safeguards' ? q.safeguards.filter((s) => s.id !== id) : q.safeguards,
            recommendations: kind === 'recommendations' ? q.recommendations.filter((r) => r.id !== id) : q.recommendations,
          })),
      })),
  }))
}
