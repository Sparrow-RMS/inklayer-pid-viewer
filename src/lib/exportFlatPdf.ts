// Export PDF without the missing-appearance problem: inklayer-react writes Ink/Square annotations with no /AP, so
// Acrobat shows nothing. We let the library build the PDF, catch the bytes it would download, draw those
// annotations into the page content (every viewer shows that) and download the result under the same name.
import { PDFArray, PDFDict, PDFDocument, PDFName, PDFNumber, LineCapStyle, rgb } from '@cantoo/pdf-lib'

const ARROW = { barb: 5.5, angle: (24 * Math.PI) / 180, width: 1.3 } // thin head; the library's is 12pt wide at width 3
const DRAWN = new Set(['Ink', 'Square'])
const num = (o: unknown) => (o instanceof PDFNumber ? o.asNumber() : undefined)
const nums = (a: PDFArray | undefined) => (a ? a.asArray().map((o) => num(o) ?? 0) : [])

// Draws every Ink and Square annotation into its page's content stream, removes them, keeps the rest (notes, links).
export async function flattenAnnotations(bytes: Uint8Array): Promise<Uint8Array> {
  const doc = await PDFDocument.load(bytes)
  for (const page of doc.getPages()) {
    const annots = page.node.Annots()
    // Annotation coordinates are in default user space, the same space the page content is drawn in (also for /Rotate pages).
    for (let i = (annots?.size() ?? 0) - 1; i >= 0; i--) {
      const a = annots?.lookupMaybe(i, PDFDict)
      const type = a?.lookupMaybe(PDFName.of('Subtype'), PDFName)?.decodeText()
      if (!a || !type || !DRAWN.has(type)) continue
      const c = nums(a.lookupMaybe(PDFName.of('C'), PDFArray))
      const color = c.length === 3 ? rgb(c[0], c[1], c[2]) : rgb(0, 0, 0)
      const opacity = num(a.lookup(PDFName.of('CA'))) ?? 1
      const bs = a.lookupMaybe(PDFName.of('BS'), PDFDict)
      const width = num(bs?.lookup(PDFName.of('W'))) ?? 1
      const line = (p: number[], q: number[], thickness: number, dash?: number[]) =>
        page.drawLine({ start: { x: p[0], y: p[1] }, end: { x: q[0], y: q[1] }, thickness, color, opacity, lineCap: LineCapStyle.Round, dashArray: dash })

      if (type === 'Square') {
        const [x0, y0, x1, y1] = nums(a.lookupMaybe(PDFName.of('Rect'), PDFArray))
        const dashed = bs?.lookupMaybe(PDFName.of('S'), PDFName)?.decodeText() === 'D'
        const dash = nums(bs?.lookupMaybe(PDFName.of('D'), PDFArray))
        page.drawRectangle({ x: x0, y: y0, width: x1 - x0, height: y1 - y0, borderColor: color, borderWidth: width, borderOpacity: opacity, borderDashArray: dashed && dash.length ? dash : undefined })
      } else {
        const isArrow = a.lookupMaybe(PDFName.of('InkLayerType'), PDFName)?.decodeText() === 'Arrow'
        const lists = a.lookupMaybe(PDFName.of('InkList'), PDFArray)?.asArray() ?? []
        for (const l of lists) {
          const flat = nums(l instanceof PDFArray ? l : undefined)
          const pts: number[][] = []
          for (let k = 0; k + 1 < flat.length; k += 2) pts.push([flat[k], flat[k + 1]])
          // The library appends 4 head points (tip, barb, barb, tip) to an arrow's shaft; redraw that head slimmer.
          const shaft = isArrow && pts.length >= 6 ? pts.slice(0, -4) : pts
          const w = isArrow ? ARROW.width : width
          for (let k = 1; k < shaft.length; k++) line(shaft[k - 1], shaft[k], w)
          if (isArrow && shaft !== pts && shaft.length >= 2 && pts.slice(-4).some((q) => q[0] !== pts[pts.length - 1][0] || q[1] !== pts[pts.length - 1][1])) {
            const [p, tip] = shaft.slice(-2)
            const dir = Math.atan2(tip[1] - p[1], tip[0] - p[0])
            for (const s of [1, -1]) {
              const t = dir + Math.PI + s * ARROW.angle
              line(tip, [tip[0] + ARROW.barb * Math.cos(t), tip[1] + ARROW.barb * Math.sin(t)], w)
            }
          }
        }
      }
      annots?.remove(i)
    }
    if (annots && annots.size() === 0) page.node.delete(PDFName.of('Annots'))
  }
  doc.setCreator('Sparrow RMS') // pdf-lib sets its own producer on load; this replaces it
  doc.setProducer('Sparrow RMS')
  return doc.save()
}

// Runs the library's exportToPdf, but holds back its download, flattens the bytes and downloads those.
// If flattening fails the library's own file is downloaded and onFlattenFailed gets the reason, so the export is never lost.
export async function exportFlatPdf(exportToPdf: (fileName?: string) => Promise<void>, onFlattenFailed: (message: string) => void, fileName?: string): Promise<void> {
  const blobs = new Map<string, Blob>()
  let caught: { blob: Blob; name: string } | undefined
  const { createObjectURL } = URL
  const click = HTMLAnchorElement.prototype.click
  // The library saves with file-saver: createObjectURL + <a download>, clicked by dispatchEvent (older paths use .click()).
  // Remember its blob and swallow only that click, whichever way it is sent.
  URL.createObjectURL = (obj: Blob | MediaSource) => {
    const url = createObjectURL.call(URL, obj)
    if (obj instanceof Blob) blobs.set(url, obj)
    return url
  }
  const hold = (a: HTMLAnchorElement) => {
    const blob = blobs.get(a.href)
    if (a.download && blob) caught = { blob, name: a.download }
    return !!(a.download && blob)
  }
  HTMLAnchorElement.prototype.click = function (this: HTMLAnchorElement) {
    if (!hold(this)) click.call(this)
  }
  // Own property on anchors only (EventTarget.prototype keeps the original); removed again in the finally.
  HTMLAnchorElement.prototype.dispatchEvent = function (this: HTMLAnchorElement, event: Event) {
    return event.type === 'click' && hold(this) ? true : EventTarget.prototype.dispatchEvent.call(this, event)
  }
  try {
    await exportToPdf(fileName)
    // file-saver sends the click from a setTimeout(0), after exportToPdf has resolved: keep holding until it arrives.
    for (let i = 0; blobs.size && !caught && i < 100; i++) await new Promise((r) => setTimeout(r, 20))
  } finally {
    URL.createObjectURL = createObjectURL
    HTMLAnchorElement.prototype.click = click
    delete (HTMLAnchorElement.prototype as Partial<HTMLAnchorElement>).dispatchEvent
  }
  if (!caught) return // the library did not use the download path we know; nothing was held back
  let out = caught.blob
  try {
    out = new Blob([(await flattenAnnotations(new Uint8Array(await caught.blob.arrayBuffer()))) as BlobPart], { type: 'application/pdf' })
  } catch (err) {
    onFlattenFailed(err instanceof Error ? err.message : String(err))
  }
  const a = document.createElement('a')
  a.href = URL.createObjectURL(out)
  a.download = caught.name
  a.click()
  // Not at once: revoking in the same tick can cancel the download before the browser has started it.
  setTimeout(() => {
    URL.revokeObjectURL(a.href)
    for (const url of blobs.keys()) URL.revokeObjectURL(url)
  }, 60_000)
}
