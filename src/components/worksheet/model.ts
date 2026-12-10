import { parameterRank, type Deviation } from '../../lib/hazopApi'

/** Deviations in the order the worksheet shows them: grouped by parameter. */
export function ordered(deviations: Deviation[]) {
  return [...deviations].sort((a, b) => parameterRank(a.parameter) - parameterRank(b.parameter) || a.position - b.position)
}
