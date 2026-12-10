import { parameterRank, type Deviation, type ItemKind } from '../../lib/hazopApi'

/** Deviations in the order the worksheet shows them: grouped by parameter. */
export function ordered(deviations: Deviation[]) {
  return [...deviations].sort((a, b) => parameterRank(a.parameter) - parameterRank(b.parameter) || a.position - b.position)
}

export interface DeletedItem {
  kind: ItemKind
  id: string
}

/** Remove the given row and its descendants from a worksheet copy. */
export function without(deviations: Deviation[], { kind, id }: DeletedItem): Deviation[] {
  if (kind === 'deviations') return deviations.filter((d) => d.id !== id)
  return deviations.map((d) => ({
    ...d,
    causes: kind === 'causes' ? d.causes.filter((c) => c.id !== id) : d.causes.map((c) => ({
      ...c,
      consequences: kind === 'consequences' ? c.consequences.filter((q) => q.id !== id) : c.consequences.map((q) => ({
        ...q,
        safeguards: kind === 'safeguards' ? q.safeguards.filter((item) => item.id !== id) : q.safeguards,
        recommendations: kind === 'recommendations' ? q.recommendations.filter((item) => item.id !== id) : q.recommendations,
      })),
    })),
  }))
}
