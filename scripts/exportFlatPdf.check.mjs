// Self-check for flattenAnnotations (no frontend test runner yet):
//   node --experimental-strip-types scripts/exportFlatPdf.check.mjs <exported.pdf> <out.pdf>
import { readFileSync, writeFileSync } from 'node:fs'
import { PDFDict, PDFDocument, PDFName } from '@cantoo/pdf-lib'
import { flattenAnnotations } from '../src/lib/exportFlatPdf.ts'

const [src, dst] = process.argv.slice(2)
const count = async (bytes) => {
  const types = []
  for (const p of (await PDFDocument.load(bytes)).getPages()) {
    const annots = p.node.Annots()
    for (let i = 0; i < (annots?.size() ?? 0); i++) types.push(annots.lookup(i, PDFDict).lookup(PDFName.of('Subtype'), PDFName).decodeText())
  }
  return types.filter((t) => t === 'Ink' || t === 'Square').length
}
const input = new Uint8Array(readFileSync(src))
const out = await flattenAnnotations(input)
writeFileSync(dst, out)
const before = await count(input), after = await count(out)
if (before === 0 || after !== 0) throw new Error(`Ink/Square annotations: ${before} before, ${after} after`)
console.log(`ok - ${before} Ink/Square annotations drawn into the page, ${after} left`)
