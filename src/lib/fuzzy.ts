/** Typo-tolerant ranking of short texts against a query, for the worksheet's "copy an existing recommendation". */

const words = (s: string) => s.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean)

/** Edit distance with adjacent swaps counted as one edit. Texts are a few words long, so O(n*m) is fine. */
function distance(a: string, b: string): number {
  const d: number[][] = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)])
  for (let j = 1; j <= b.length; j++) d[0][j] = j
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1))
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1)
    }
  }
  return d[a.length][b.length]
}

/** 0 for no match, up to 1 for an exact word. */
function wordScore(q: string, w: string): number {
  if (q === w) return 1
  if (w.startsWith(q)) return 0.9
  if (q.length >= 3 && w.includes(q)) return 0.7
  const allowed = q.length <= 2 ? 0 : q.length <= 6 ? 1 : 2 // one- and two-letter words must be typed right
  const best = distance(q, w)
  return best <= allowed ? 0.6 - 0.1 * best : 0
}

/** Items whose text matches every word of the query, best first. An empty query matches nothing. */
export function fuzzyRank<T>(query: string, items: T[], textOf: (item: T) => string, limit = 5): T[] {
  const q = words(query)
  if (q.length === 0) return []
  const scored: { item: T; score: number }[] = []
  for (const item of items) {
    const w = words(textOf(item))
    let total = 0
    for (const token of q) {
      const best = Math.max(0, ...w.map((x) => wordScore(token, x)))
      if (best === 0) {
        total = -1
        break
      }
      total += best
    }
    if (total > 0) scored.push({ item, score: total / q.length })
  }
  // Stable for ties, so earlier (same node, earlier row) items stay first.
  return scored.sort((a, b) => b.score - a.score).slice(0, limit).map((s) => s.item)
}

/** The words of `text` the query matched, to show in bold: splits into [text, matched] parts. */
export function highlightParts(query: string, text: string): { text: string; match: boolean }[] {
  const q = words(query)
  return text.split(/([A-Za-z0-9]+)/).filter((p) => p !== '').map((p) => ({ text: p, match: /^[A-Za-z0-9]+$/.test(p) && q.some((t) => wordScore(t, p.toLowerCase()) > 0) }))
}
