// Dev-only review page for the drawing: open /dev-drawing.html on `npm run dev`. Not in the production build, nothing imports it.
// The real PdfAnnotator, the real node dock, floating cards, zoom and gestures; SAMPLE nodes (hand-placed boxes on the sample drawing), no agent, no run, no network.
import { useEffect, useMemo, useRef, useState } from 'react'
import { PdfAnnotator } from 'inklayer-react'
import { Button, NodeChip, Chip } from '..'
import DrawingDock from '../../components/DrawingDock'
import StageOverlay from '../../components/StageOverlay'
import ViewerToolbar from '../../components/ViewerToolbar'
import type { ReviewedNode } from '../../components/ChatPanel'
import { pickNodeColor } from '../../lib/annotationFromNode'
import { nodeNumberOf, nodeRegion } from '../../lib/nodeRegion'
import { installViewerGestures } from '../../lib/viewerGestures'
import { useViewSnapshot } from '../../lib/useViewSnapshot'
import { clearZoom, toggleZoom, trackViewer, type ZoomRegion } from '../../lib/viewportZoom'

// /agent is proxied to the agent, so the fixture is read through Vite's /@fs route.
const pdfUrl = '/@fs/C:/Apoorav/inklayer-harness/agent/tests/fixtures/pid-sample.pdf'

const node = (nodeNumber: number, label: string, x: number, y: number, width: number, height: number): ReviewedNode => ({
  shapeType: 'rect', pageIndex: 0, label, description: 'SAMPLE', bbox: { x, y, width, height }, status: 'pending', colorIndex: nodeNumber - 1, nodeNumber,
})
const NODES = [
  node(1, 'N1 Surge drum', 0.04, 0.2, 0.3, 0.38),
  node(2, 'N2 Charge pumps', 0.3, 0.52, 0.3, 0.2),
  node(3, 'N3 Preheater', 0.62, 0.44, 0.22, 0.22),
  node(4, 'N4 Flare header', 0.2, 0.1, 0.4, 0.06),
  node(5, 'N5 Title block', 0.74, 0.88, 0.26, 0.12),
  node(6, 'N6 Notes', 0.05, 0.75, 0.4, 0.15),
]
const POINT: ZoomRegion = { id: 'zp:1', label: 'inlet', page: 0, bbox: [0.06, 0.34, 0.12, 0.08] }

export default function DrawingPage() {
  const [data, setData] = useState<ArrayBuffer | null>(null)
  const [ready, setReady] = useState(false)
  const [few, setFew] = useState(false)
  const [marks, setMarks] = useState(true)
  const host = useRef<HTMLDivElement>(null)
  const { active } = useViewSnapshot()
  const nodes = few ? NODES.slice(0, 0) : NODES
  useEffect(() => { fetch(pdfUrl).then((r) => r.arrayBuffer()).then(setData) }, [])
  useEffect(() => installViewerGestures(), [])
  useEffect(() => { if (!ready) return; void clearZoom({ animate: false }); return trackViewer() }, [ready])
  useEffect(() => { // the engine has no ready callback worth using here: poll for the first loaded page
    if (!data) return
    const t = window.setInterval(() => { if (document.querySelector('.pdfViewer .page[data-loaded]')) { setReady(true); window.clearInterval(t) } }, 200)
    return () => window.clearInterval(t)
  }, [data])
  const pdf = useMemo(() => data?.slice(0) ?? null, [data]) // a new buffer on every render would reload the document
  if (!pdf) return <p style={{ padding: 16 }}>Loading…</p>
  return (
    <div style={{ position: 'fixed', inset: 0, display: 'grid', gridTemplateRows: 'auto minmax(0, 1fr)', font: '14px var(--font-ui)' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', padding: '8px 12px', borderBottom: '1px solid var(--line)' }}>
        <b>Drawing review page: SAMPLE nodes, no agent</b>
        <span>Stand-ins for the chat chips:</span>
        {NODES.slice(0, 3).map((n) => <NodeChip key={n.nodeNumber} color={pickNodeColor(n.colorIndex)} pressed={nodeNumberOf(active?.id) === n.nodeNumber} onClick={() => void toggleZoom(nodeRegion(n))}>N{n.nodeNumber}</NodeChip>)}
        <Chip pressed={active?.id === POINT.id} onClick={() => void toggleZoom(POINT)}>zoom point: inlet</Chip>
        <Button size="sm" onClick={() => setFew(!few)}>{few ? 'Show the 6 nodes' : 'Show no nodes (empty dock)'}</Button>
        <Button size="sm" onClick={() => void clearZoom()}>Fit (toolbar stand-in)</Button>
      </div>
      <div className="ds-stage">
        <div ref={host} className="ds-stage-draw">
          <PdfAnnotator key="d" title="sample" data={pdf} locale="en-US" appearance="light" initialScale="page-fit" actions={(a) => <ViewerToolbar {...a} onRunPipeline={() => {}} onRunHarness={() => {}} onOpenPackage={() => {}} onOpenBots={() => {}} onOpenRecommendations={() => {}} hasStudy onOpen3d={() => {}} onOpenNodes3d={() => {}} onExportFailed={() => {}} is3dBusy={false} packageProgress={{ provided: 1, total: 7 }} isAnalyzing={false} nodes={NODES} onJumpToNode={() => {}} onOpenChat={() => {}} is3dOpen={false} on2d={() => {}} />} layoutStyle={{ width: '100%', height: '100%' }} user={{ id: 'u', name: 'U' }} />
          <StageOverlay host={host} ready={ready} nodes={nodes} />
        </div>
        <DrawingDock nodes={nodes} onShowNode={(n) => void toggleZoom(nodeRegion(n))} marksOn={marks} marksDisabled={!ready} onToggleMarks={() => setMarks(!marks)} />
      </div>
    </div>
  )
}
