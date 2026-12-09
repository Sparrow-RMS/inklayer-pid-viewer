import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { PdfAnnotator } from 'inklayer-react'
import 'inklayer-react/style'
import ChatPanel, { makeMessageId, type ChatMessage, type NodeStatus, type ProposedNode, type ReviewedNode } from './components/ChatPanel'
import NodeMergeMenu, { type MergeTarget } from './components/NodeMergeMenu'
import HazopWorksheet from './components/HazopWorksheet'
import RecommendationsModal from './components/RecommendationsModal'
import StudyPackage from './components/StudyPackage'
import BotsPanel from './components/BotsPanel'
import Plant3DView from './components/Plant3DView'
import UploadScreen from './components/UploadScreen'
import PipelineRunDialog, { type PipelineRun } from './components/PipelineRunDialog'
// Three.js is only downloaded when the window is first opened.
const PlantNodes3D = lazy(() => import('./components/PlantNodes3D'))
import './components/ViewerToolbar.css'
import { getPackage, type StudyPackage as Package } from './lib/studyApi'
import { getSummary, studyIdFor, worksheetNodeId } from './lib/hazopApi'
import { renderPdfPagesToImages } from './lib/renderPdfPages'
import { nodeToAnnotation, hazopNodeToAnnotations, pickNodeColor, type Annotation, type PageDimensions } from './lib/annotationFromNode'
import { pipelineNodesToProposedNodes, isPipelineNodeFile } from './lib/pipelineNodes'
import { formatValidation, runPipeline } from './lib/runPipeline'
import { openSavedDrawing, type SavedDrawing, type SavedNodes } from './lib/libraryApi'
import { describeTool, getChatHistory, sendChat } from './lib/chatApi'
import { DENIED, useRole } from './lib/role'

// Room taken by PdfAnnotator's own header controls left of our toolbar.
const TOOLBAR_LEADING_PX = 120

// Must match the width baked into ChatPanel.css (.chat-panel). PdfAnnotator's
// own layout math needs a concrete size up front, so this can't be handed to
// it as a flex/percentage size — see the layoutStyle comment below.
const CHAT_WIDTH_PX = 360

const ICON = { viewBox: '0 0 16 16', 'aria-hidden': true } as const

function Toolbar(props: {
  exportToPdf: (fileName?: string) => Promise<void>
  onRunPipeline: () => void
  onOpenPackage: () => void
  onOpenBots: () => void
  onOpenRecommendations: () => void
  /** False until the drawing's study id is known. */
  hasStudy: boolean
  onOpen3d: () => void
  onOpenNodes3d: () => void
  /** True while Sparrow is still drawing the 3D view. */
  is3dBusy: boolean
  /** e.g. "3/7"; null until the package has loaded. */
  packageProgress: { provided: number; total: number } | null
  isAnalyzing: boolean
  /** Set while a run's progress dialog exists: the busy Run button reopens it. */
  onShowProgress?: () => void
  maxWidth: string
  /** The nodes in the chat, for the jump-to-node list. */
  nodes: { nodeNumber: number; label: string; colorIndex: number }[]
  onJumpToNode: (nodeNumber: number) => void
}) {
  const { isAdmin } = useRole()
  const [menu, setMenu] = useState<'3d' | 'jump' | null>(null)
  const [menuPos, setMenuPos] = useState<{ top: number; left?: number; right?: number }>({ top: 0 })
  const toggle = (which: '3d' | 'jump', e: React.MouseEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    setMenuPos(which === 'jump' ? { top: r.bottom + 4, left: r.left } : { top: r.bottom + 4, right: window.innerWidth - r.right })
    setMenu((m) => (m === which ? null : which))
  }
  useEffect(() => {
    if (!menu) return
    // A press inside any dock menu is that menu's own business (its button toggles it).
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !(e.target as Element).closest('.viewer-toolbar-menu, .viewer-toolbar-menu-list')) setMenu(null)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [menu])
  const missing = props.packageProgress && props.packageProgress.provided < props.packageProgress.total
  return (
    // Never scrolls: ViewerToolbar.css drops labels to icons when narrow. The 3D menu is position: fixed so nothing clips it.
    <div className="viewer-toolbar" style={{ maxWidth: props.maxWidth }}>
      {/* Runs the step1→2→3 LangGraph agent (agent/, `uv run hazop-agent
          serve`) on the open PDF and paints its nodes when it finishes. */}
      {props.isAnalyzing && props.onShowProgress ? (
        <button className="primary" onClick={props.onShowProgress} title="Show the run's progress">
          Running… view progress
        </button>
      ) : (
        <button className="primary" aria-label="Run HAZOP pipeline" onClick={props.onRunPipeline} disabled={props.isAnalyzing || !isAdmin} title={isAdmin ? undefined : DENIED}>
          <svg {...ICON}><path d="M4.5 3v10l8-5z" /></svg>
          {props.isAnalyzing ? 'Running…' : <>Run<span className="viewer-toolbar-label"> HAZOP pipeline</span></>}
        </button>
      )}
      {props.nodes.length > 0 && (
        <div className="viewer-toolbar-menu">
          <button aria-label="Jump to node in chat" aria-haspopup="menu" aria-expanded={menu === 'jump'} onClick={(e) => toggle('jump', e)}>
            <svg {...ICON}><path d="M3 4h10M3 8h10M3 12h6" /></svg>
            <span className="viewer-toolbar-label">Nodes</span>
            <span className="viewer-toolbar-pill viewer-toolbar-count">{props.nodes.length}</span>
            <svg {...ICON}><path d="M4 6l4 4 4-4" /></svg>
          </button>
          {menu === 'jump' && (
            <div className="viewer-toolbar-menu-list viewer-toolbar-nodes" role="menu" style={menuPos}>
              {props.nodes.map((n) => (
                <button key={n.nodeNumber} role="menuitem" onClick={() => { setMenu(null); props.onJumpToNode(n.nodeNumber) }}>
                  <span className="viewer-toolbar-chip" style={{ '--chip': pickNodeColor(n.colorIndex) } as React.CSSProperties}>N{n.nodeNumber}</span>
                  <span className="viewer-toolbar-node-name">{n.label.replace(/^N\d+\s+/, '')}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      <span className="viewer-toolbar-spacer" />
      {/* Every recommendation of the drawing, with its node and cause. */}
      <button aria-label="Recommendations" disabled={!props.hasStudy} onClick={props.onOpenRecommendations} title="List every recommendation of this drawing and jump to it in the worksheet">
        <svg {...ICON}><path d="M3 3.5h10v7H8l-3 3v-3H3zM6 6.5h4" /></svg>
        <span className="viewer-toolbar-label">Recommendations</span>
      </button>
      {/* The documents a HAZOP team asks for before it starts, and how many are in. */}
      <button aria-label="Study package" onClick={props.onOpenPackage} title="Attach the PFD, layout, C&E, process description, set values and data sheets for this drawing">
        <svg {...ICON}><path d="M2.5 4.5h4l1.5 1.5h5.5v6.5h-11z" /></svg>
        <span className="viewer-toolbar-label">Study package</span>
        {props.packageProgress && <span className={`viewer-toolbar-pill${missing ? ' warn' : ''}`}>{props.packageProgress.provided}/{props.packageProgress.total}</span>}
      </button>
      {/* The HAZOP team's members: built-in Bots, your own agents, and what each may use (agent/src/hazop_agent/bots/). */}
      <button aria-label="Bots" onClick={props.onOpenBots} title="Make Bots, give them drawing tools and MCP servers, or connect your own agent">
        <svg {...ICON}><rect x="2.5" y="5" width="11" height="8" rx="1.5" /><path d="M8 5V2.5M6 9v.5M10 9v.5" /></svg>
        <span className="viewer-toolbar-label">Bots</span>
      </button>
      <div className="viewer-toolbar-menu">
        <button aria-label="3D" aria-haspopup="menu" aria-expanded={menu === '3d'} onClick={(e) => toggle('3d', e)}>
          <svg {...ICON}><path d="M8 1.5l5.5 3v7L8 14.5l-5.5-3v-7zM2.5 4.5L8 8l5.5-3.5M8 8v6.5" /></svg>
          <span className="viewer-toolbar-label">3D</span>
          <svg {...ICON}><path d="M4 6l4 4 4-4" /></svg>
        </button>
        {menu === '3d' && (
          <div className="viewer-toolbar-menu-list" role="menu" style={menuPos}>
            {/* Sparrow draws the drawing as a 3D plant (agent/src/hazop_agent/plant3d.py). */}
            <button role="menuitem" onClick={() => { setMenu(null); props.onOpen3d() }}>
              <span>{props.is3dBusy ? '3D view (building…)' : '3D view'}<small>Whole drawing as a plant model, drawn by Sparrow</small></span>
            </button>
            {/* The pipeline's own items and pipes in 3D, coloured by HAZOP node (agent/src/hazop_agent/plant_scene.py). */}
            <button role="menuitem" onClick={() => { setMenu(null); props.onOpenNodes3d() }}>
              <span>Nodes in 3D<small>HAZOP nodes from the pipeline results</small></span>
            </button>
          </div>
        )}
      </div>
      <button className="icon" aria-label="Export PDF" title="Export PDF" onClick={() => props.exportToPdf()}>
        <svg {...ICON}><path d="M4 1.5h5.5L12.5 4.5v10h-8.5zM9.5 1.5v3h3M8 7v4M6.2 9.3L8 11l1.8-1.7" /></svg>
      </button>
    </div>
  )
}

export default function App({ embedded = false }: { embedded?: boolean }) {
  // The signed-in person, as the reviewer on the nodes this session paints.
  const { user, canEditWorksheet } = useRole()
  const REVIEWER = useMemo(() => ({ id: user?.id ?? 'unknown', name: user?.name ?? 'Reviewer' }), [user])
  const [pdfData, setPdfData] = useState<ArrayBuffer | null>(null)
  const [fileName, setFileName] = useState('')
  const [chatCollapsed, setChatCollapsed] = useState(false)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [isBusy, setIsBusy] = useState(false)
  // The progress dialog for a fresh (uncached) pipeline run; null for cached runs.
  const [pipelineRun, setPipelineRun] = useState<PipelineRun | null>(null)
  const [pageDims, setPageDims] = useState<Record<number, PageDimensions>>({})
  // Empty by default: the node rules already target 4–5 nodes per sheet. A
  // number here asks for the rules' "reduced option" (fewer, merged nodes).
  const maxNodes: number | null = null

  // Every proposed node is painted onto the PDF the moment it's proposed —
  // pending (dashed) until accepted (solid) or rejected (removed) — fed to
  // PdfAnnotator via initialAnnotations. That prop is only read at mount, so
  // any change means remounting (bumping annotatorKey); annotatorApiRef lets
  // us pull whatever the human already drew first, so a remount doesn't lose it.
  const [canvasAnnotations, setCanvasAnnotations] = useState<Annotation[]>([])
  const [annotatorKey, setAnnotatorKey] = useState(0)
  const annotatorApiRef = useRef<{ getAnnotations: () => Annotation[] } | null>(null)
  // messageId:nodeIndex -> that node's current annotation(s). A single-shot
  // 'path'/'rect' node paints exactly one; a pipeline-loaded 'hazop' node can
  // paint several (one per traced route it clustered), which is why this is
  // an array rather than one annotation per key.
  const paintedNodes = useRef(new Map<string, Annotation[]>())
  // messageId:nodeIndex -> the stable id (or id prefix, for a multi-shape
  // hazop node) assigned the FIRST time that node was painted. Every later
  // repaint (accept/reject/undo/merge) reuses it, so InkLayer restyles the
  // same underlying shape(s) in place instead of drawing new ones.
  const paintedNodeIdPrefix = useRef(new Map<string, string>())
  // Ids of painted shapes whose node has since been cleared (see clearPaintedNodes).
  const retiredNodeIds = useRef(new Set<string>())
  // Monotonically increasing, never reused within a session — so undoing and
  // re-accepting a node doesn't collide with another node's color.
  const nextColorIndexRef = useRef(0)
  // Same idea, starting at 1 — this becomes both the "Node N" name shown on
  // InkLayer's own hover label and its stable reference number.
  const nextNodeNumberRef = useRef(1)
  // Captured on every mousedown inside the viewer, in plain screen
  // coordinates — this is what lets the merge menu open right at the click,
  // with no Konva/zoom coordinate math involved.
  const lastClickPos = useRef({ x: 0, y: 0 })
  const [mergeMenu, setMergeMenu] = useState<{ key: string; x: number; y: number } | null>(null)

  // HAZOP worksheets are stored per drawing under the pipeline's job id for
  // this PDF (name slug + content hash), so they come back with the file.
  const [studyId, setStudyId] = useState<string | null>(null)
  const [worksheetNode, setWorksheetNode] = useState<ReviewedNode | null>(null)
  // node id -> row count, for the "HAZOP worksheet (n)" buttons.
  const [worksheetCounts, setWorksheetCounts] = useState<Record<string, number>>({})
  // Supporting documents for this drawing and their readiness checklist.
  const [studyPackage, setStudyPackage] = useState<Package | null>(null)
  const [packageOpen, setPackageOpen] = useState(false)
  const [botsOpen, setBotsOpen] = useState(false)
  const [recsOpen, setRecsOpen] = useState(false)
  // Set by "Show in worksheet"; `seq` makes the same target fire again.
  const [worksheetFocus, setWorksheetFocus] = useState<{ anchor: string; seq: number } | null>(null)
  const [plant3dOpen, setPlant3dOpen] = useState(false)
  const [plant3dBusy, setPlant3dBusy] = useState(false)
  const closePlant3d = useCallback(() => setPlant3dOpen(false), [])
  const [nodes3dOpen, setNodes3dOpen] = useState(false)
  const closeNodes3d = useCallback(() => setNodes3dOpen(false), [])

  // Called wherever the open PDF changes, so nothing from the last drawing lingers.
  const resetWorksheets = useCallback(() => {
    setRecsOpen(false)
    setStudyId(null)
    setWorksheetNode(null)
    setWorksheetCounts({})
    setStudyPackage(null)
    setPackageOpen(false)
    setPlant3dOpen(false)
    setNodes3dOpen(false)
  }, [])

  // The portal's breadcrumb asks for the upload page, same as the toolbar's "new file".
  useEffect(() => {
    const back = () => {
      resetWorksheets()
      setPdfData(null)
    }
    window.addEventListener('inklayer:new-file', back)
    return () => window.removeEventListener('inklayer:new-file', back)
  }, [resetWorksheets])

  useEffect(() => {
    if (!pdfData) return
    let cancelled = false
    void (async () => {
      const id = savedStudyId.current ?? (await studyIdFor(fileName, pdfData))
      if (cancelled) return
      setStudyId(id)
      try {
        const turns = await getChatHistory(id)
        if (cancelled) return
        if (turns.length > 0)
          setMessages((prev) => [
            ...prev,
            { id: makeMessageId(), role: 'assistant', kind: 'text', text: `Earlier conversation on ${fileName}:` },
            ...turns.map((t) => ({ id: makeMessageId(), role: t.role, kind: 'text' as const, text: t.text, display: t.display })),
          ])
      } catch (err) {
        console.warn('[pid-viewer] could not load the chat history', err)
      }
      try {
        const counts = await getSummary(id)
        if (cancelled) return
        setWorksheetCounts(counts)
      } catch (err) {
        console.warn('[pid-viewer] could not load HAZOP worksheet counts', err)
      }
      try {
        const pkg = await getPackage(id)
        if (!cancelled) setStudyPackage(pkg)
      } catch (err) {
        console.warn('[pid-viewer] could not load the study package', err)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [pdfData, fileName])

  const handleWorksheetRowsChanged = useCallback((nodeId: string, count: number) => {
    setWorksheetCounts((prev) => (prev[nodeId] === count ? prev : { ...prev, [nodeId]: count }))
  }, [])

  const openWorksheet = useCallback((node: ReviewedNode) => {
    setMergeMenu(null)
    setWorksheetFocus(null) // a target from an earlier "Show in worksheet" must not fire again
    setWorksheetNode(node)
  }, [])

  // Whether an annotation id belongs to one of our own painted nodes. This
  // is NOT the same as checking annotation.extensions.hazopNode — InkLayer's
  // internal round-trip (Annotation -> IAnnotationStore -> Annotation, which
  // happens on every getAnnotations() call and every onAnnotationSelected
  // event) only reconstructs extensions from its own known keys (konva,
  // pdfjs, legacy) and silently drops any custom key we set, including ours.
  // paintedNodes is data we own directly, so it's the only reliable source
  // of "is this ours" — never round-tripped through that lossy conversion.
  const findKeyForAnnotationId = useCallback((id: string): string | null => {
    for (const [key, annotations] of paintedNodes.current.entries()) {
      if (annotations.some((a) => a.id === id)) return key
    }
    return null
  }, [])

  // Re-derives canvasAnnotations from paintedNodes + whatever the human has
  // drawn by hand (identified by id NOT being one of ours, so we don't
  // double-count our own shapes), then remounts to show it.
  const syncCanvas = useCallback(() => {
    const humanDrawn = (annotatorApiRef.current?.getAnnotations() ?? []).filter(
      (a) => !findKeyForAnnotationId(a.id) && !retiredNodeIds.current.has(a.id),
    )
    setCanvasAnnotations([...humanDrawn, ...Array.from(paintedNodes.current.values()).flat()])
    setAnnotatorKey((k) => k + 1)
  }, [findKeyForAnnotationId])

  // Forgets every painted node, numbered from 1 again. Their shapes are still
  // on the canvas until the next remount, and once they're out of
  // paintedNodes syncCanvas would keep them as hand-drawn, so their ids are
  // retired first.
  const clearPaintedNodes = useCallback(() => {
    for (const annotations of paintedNodes.current.values()) for (const a of annotations) retiredNodeIds.current.add(a.id)
    paintedNodes.current.clear()
    paintedNodeIdPrefix.current.clear()
    nextColorIndexRef.current = 0
    nextNodeNumberRef.current = 1
  }, [])


  // PdfAnnotator's `data` prop is handed to pdfjs, which may transfer/detach
  // the underlying ArrayBuffer. Remounting (for a new accepted annotation)
  // needs a fresh, un-detached copy each time.
  const viewerData = useMemo(() => pdfData?.slice(0) ?? null, [pdfData, annotatorKey])

  // A reopened drawing keeps its saved job id as the study id: runs made by the harness carry a
  // suffix the file name + PDF hash can't reproduce, which left their worksheets looking empty.
  const savedStudyId = useRef<string | null>(null)

  const handleFile = useCallback((file: File, jobId?: string) => {
    file.arrayBuffer().then((buf) => {
      savedStudyId.current = typeof jobId === 'string' ? jobId : null
      resetWorksheets()
      // Nothing painted on the last drawing belongs on this one.
      clearPaintedNodes()
      setCanvasAnnotations([])
      setMergeMenu(null)
      setMessages((prev) => prev.filter((m) => m.kind !== 'nodes'))
      setPdfData(buf)
      setFileName(file.name)
    })
  }, [resetWorksheets, clearPaintedNodes])

  // node.shapeType picks the converter: 'hazop' can produce several
  // annotations (one per traced route it clustered), 'path'/'rect' always
  // produce exactly one — wrapped in an array so paintedNodes stays one
  // shape regardless of which kind of node this is.
  const annotationsForNode = useCallback(
    (node: ProposedNode, dims: PageDimensions, idPrefix: string, review: 'pending' | 'accepted', colorIndex: number, nodeNumber: number): Annotation[] =>
      node.shapeType === 'hazop'
        ? hazopNodeToAnnotations(node, dims, REVIEWER, colorIndex, idPrefix, review, nodeNumber)
        : [nodeToAnnotation(node, dims, REVIEWER, colorIndex, idPrefix, review, nodeNumber)],
    [REVIEWER],
  )

  // Assigns each new node a color + id, paints it onto the PDF immediately
  // as pending (dashed), and returns the chat-card versions of the nodes.
  // Shared by handleInsertTestNode and paintPipelineDocument.
  const paintProposedNodes = useCallback(
    (nodes: ProposedNode[], messageId: string, dimsMap: Record<number, PageDimensions>): ReviewedNode[] => {
      const reviewed: ReviewedNode[] = nodes.map((node, i) => {
        // A pipeline node's label carries its number ("N3 …"), kept stable
        // through merges, so the drawing and the cards use the same numbers,
        // and its colour follows the number: after a merge every node keeps
        // its colour, and the merged node keeps the one of the node it
        // survives as.
        const labelled = /^N(\d+)\b/.exec(node.label)?.[1]
        const nodeNumber = labelled ? Number(labelled) : nextNodeNumberRef.current
        nextNodeNumberRef.current = Math.max(nextNodeNumberRef.current, nodeNumber) + 1
        const colorIndex = labelled ? nodeNumber - 1 : nextColorIndexRef.current++
        const dims = dimsMap[node.pageIndex]
        if (dims) {
          const key = `${messageId}:${i}`
          const idPrefix = crypto.randomUUID()
          paintedNodeIdPrefix.current.set(key, idPrefix)
          paintedNodes.current.set(key, annotationsForNode(node, dims, idPrefix, 'pending', colorIndex, nodeNumber))
        } else {
          console.warn('[pid-viewer] no page dimensions recorded for page', node.pageIndex, '— cannot paint this node')
        }
        return { ...node, status: 'pending', colorIndex, nodeNumber }
      })
      syncCanvas()
      return reviewed
    },
    [syncCanvas, annotationsForNode],
  )

  // One entry per node number (a later card replaces an earlier one), in order.
  const chatNodes = useMemo(() => {
    const byNumber = new Map<number, { label: string; colorIndex: number }>()
    for (const m of messages) if (m.kind === 'nodes') for (const n of m.nodes) byNumber.set(n.nodeNumber, { label: n.label, colorIndex: n.colorIndex })
    return [...byNumber].sort((a, b) => a[0] - b[0]).map(([nodeNumber, v]) => ({ nodeNumber, ...v }))
  }, [messages])
  // The drawing's nodes as ReviewedNodes (a later card replaces an earlier one), in order.
  const reviewedNodes = useMemo(() => {
    const byNumber = new Map<number, ReviewedNode>()
    for (const m of messages) if (m.kind === 'nodes') for (const n of m.nodes) byNumber.set(n.nodeNumber, n)
    return [...byNumber.values()].sort((a, b) => a.nodeNumber - b.nodeNumber)
  }, [messages])
  const jumpToNode = useCallback((nodeNumber: number) => {
    setChatCollapsed(false)
    // After the panel has had a render to open.
    setTimeout(() => {
      const cards = document.querySelectorAll(`[data-node-number="${nodeNumber}"]`)
      cards[cards.length - 1]?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }, 0)
  }, [])

  const addAssistantText = useCallback((text: string) => {
    setMessages((prev) => [...prev, { id: makeMessageId(), role: 'assistant', kind: 'text', text }])
  }, [])

  // Paints a step3.json / step3-consolidated.json document: one card and one
  // set of shapes per node. Every node's bbox/routes are already normalized
  // page fractions computed from step 1's real entity geometry, so nothing
  // here re-derives or re-guesses a coordinate; this only maps the pipeline's
  // JSON shape onto the frontend's node type. Shared by the file loader, the
  // agent run and the chat.
  const paintPipelineDocument = useCallback(
    async (document: unknown, source: string, replace = false, announce = !replace) => {
      if (!pdfData) return
      if (!isPipelineNodeFile(document)) {
        addAssistantText(`${source} doesn't look like a step3.json / step3-consolidated.json export (expected { pages: [{ pageIndex, nodes }] }).`)
        return
      }

      const nodes = pipelineNodesToProposedNodes(document)
      if (nodes.length === 0) {
        addAssistantText(`${source} loaded, but it has no nodes to paint.`)
        return
      }

      // Same page-dimension lookup every other painting path does, so
      // Accept/Reject/Merge have what they need for whichever pages this
      // document's nodes actually reference.
      const pages = await renderPdfPagesToImages(pdfData)
      const dimsMap: Record<number, PageDimensions> = {}
      for (const p of pages) dimsMap[p.pageIndex] = { width: p.pdfWidth, height: p.pdfHeight }
      setPageDims((prev) => ({ ...prev, ...dimsMap }))

      if (replace) {
        // The breakdown changed (an edit from the chat, or a new pipeline
        // run): the new one replaces every node card and painted node,
        // numbered from 1 again.
        clearPaintedNodes()
      }
      const messageId = makeMessageId()
      const reviewedNodes = paintProposedNodes(nodes, messageId, dimsMap)
      setMessages((prev) => [
        ...(replace ? prev.filter((m) => m.kind !== 'nodes') : prev),
        ...(!announce
          ? []
          : [{ id: makeMessageId(), role: 'assistant' as const, kind: 'text' as const, text: `Loaded ${nodes.length} node${nodes.length === 1 ? '' : 's'} from ${source}.` }]),
        { id: messageId, role: 'assistant', kind: 'nodes', nodes: reviewedNodes },
      ])
    },
    [pdfData, paintProposedNodes, addAssistantText, clearPaintedNodes],
  )

  // The chat assistant, on the drawing's thread (its study / job id, the same
  // thread the pipeline runs under). It can merge, rename and undo nodes; the
  // new breakdown replaces the cards and the painting.
  // A Bot tried in the Bots panel changed the node breakdown: repaint, as for the chat assistant.
  const handleBotNodesChanged = useCallback(
    (document: unknown) => {
      void paintPipelineDocument(document, 'a Bot', true)
      if (studyId) getSummary(studyId).then(setWorksheetCounts, () => {})
    },
    [paintPipelineDocument, studyId],
  )

  const handleSend = useCallback(
    async (text: string, display?: string) => {
      setMessages((prev) => [...prev, { id: makeMessageId(), role: 'user', kind: 'text', text, display }])
      if (!studyId) {
        addAssistantText('Open a drawing first: the conversation belongs to the drawing.')
        return
      }
      const threadId = studyId
      setIsBusy(true)
      const statusId = makeMessageId()
      setMessages((prev) => [...prev, { id: statusId, role: 'assistant', kind: 'text', text: 'Thinking…' }])
      const setStatus = (status: string) =>
        setMessages((prev) => prev.map((m) => (m.id === statusId && m.kind === 'text' ? { ...m, text: status } : m)))
      const reply = (answer: string) =>
        setMessages((prev) => [...prev.filter((m) => m.id !== statusId), { id: makeMessageId(), role: 'assistant', kind: 'text', text: answer }])
      let replied = false
      try {
        await sendChat(threadId, text, (event) => {
          if (event.type === 'tool') setStatus(describeTool(event.name))
          else if (event.type === 'nodes') {
            void paintPipelineDocument(event.document, 'the assistant', true)
            getSummary(threadId).then(setWorksheetCounts, () => {})
          } else if (event.type === 'message') {
            replied = true
            reply(event.text)
          } else if (event.type === 'error') {
            replied = true
            reply(`The assistant failed: ${event.message}`)
          }
        }, display)
        if (!replied) reply('(no reply)')
      } catch (err) {
        if ((err as { status?: number }).status === 422) reply(`The assistant didn't accept that message: ${(err as Error).message}`)
        else reply(`The assistant isn't reachable: ${(err as Error).message}. Is the agent server running (\`uv run hazop-agent serve\` in agent/)?`)
      } finally {
        setIsBusy(false)
      }
    },
    [studyId, paintPipelineDocument, addAssistantText],
  )

  // Reopening a drawing already analysed (the upload screen's list): its PDF
  // goes through handleFile under its original name, so the job id, worksheets,
  // study package and chat come back with it; its saved nodes are painted once
  // the PDF is in (painting needs the loaded PDF's page sizes).
  const [openingSaved, setOpeningSaved] = useState<string | null>(null)
  const [openSavedError, setOpenSavedError] = useState<string | null>(null)
  // A hand-off to the effect below, not something to render: a ref.
  const savedToPaint = useRef<SavedNodes | null>(null)

  const handleOpenSaved = useCallback(
    async (drawing: SavedDrawing) => {
      setOpeningSaved(drawing.jobId)
      setOpenSavedError(null)
      try {
        const { pdf, nodes } = await openSavedDrawing(drawing.jobId)
        savedToPaint.current = nodes
        handleFile(new File([pdf], drawing.fileName, { type: 'application/pdf' }), drawing.jobId)
        setChatCollapsed(false)
      } catch (err) {
        setOpenSavedError(err instanceof Error ? err.message : String(err))
      } finally {
        setOpeningSaved(null)
      }
    },
    [handleFile],
  )

  useEffect(() => {
    const saved = savedToPaint.current
    if (!pdfData || !saved) return
    savedToPaint.current = null
    void paintPipelineDocument(saved.document, 'your saved run', true, false).then(() => {
      // The full rule-check report was shown when the run finished; reopening gives the count.
      const counts = saved.validation.reduce((sum, p) => ({ error: sum.error + (p.counts.error ?? 0), warning: sum.warning + (p.counts.warning ?? 0) }), { error: 0, warning: 0 })
      const checks = saved.validation.length ? ` Node-rule checks: ${counts.error} error${counts.error === 1 ? '' : 's'}, ${counts.warning} warning${counts.warning === 1 ? '' : 's'}.` : ''
      addAssistantText(`Reopened ${fileName} with the nodes from its last HAZOP run${saved.consolidated ? ' (reduced breakdown)' : ''}. Its worksheets and this chat are as you left them.${checks}`)
    })
  }, [pdfData, paintPipelineDocument, addAssistantText, fileName])

  // Sends the open PDF to the LangGraph agent and runs every step in one
  // request. A single chat message is updated in place with the latest
  // progress line, then the result is painted like a loaded file.
  const handleRunPipeline = useCallback(async () => {
    if (!pdfData || isBusy) return
    setIsBusy(true)
    setChatCollapsed(false)

    const statusId = makeMessageId()
    const setStatus = (text: string) =>
      setMessages((prev) => prev.map((m) => (m.id === statusId && m.kind === 'text' ? { ...m, text } : m)))
    setMessages((prev) => [...prev, { id: statusId, role: 'assistant', kind: 'text', text: 'Starting the HAZOP pipeline…' }])
    setPipelineRun(null)
    const updateRun = (update: (run: PipelineRun) => Partial<PipelineRun>) =>
      setPipelineRun((run) => (run ? { ...run, ...update(run) } : run))

    try {
      const outcome: { result?: { document: unknown; source: string; report: string }; failure?: string } = {}
      await runPipeline(pdfData.slice(0), fileName, maxNodes, (event) => {
        if (event.type === 'run') {
          if (!event.cached)
            setPipelineRun({ open: true, phase: 'running', startedAt: Date.now(), lines: [], steps: {}, consolidating: maxNodes !== null })
        } else if (event.type === 'progress') {
          setStatus(`Pipeline running… ${event.message.trim()}`)
          updateRun((run) => ({ lines: [...run.lines, event.message].slice(-500) }))
        } else if (event.type === 'step') {
          setStatus(`Pipeline running… ${event.step} ${event.status}`)
          updateRun((run) => ({ steps: { ...run.steps, [event.step]: event.status } }))
        } else if (event.type === 'error') outcome.failure = event.message
        else if (event.type === 'result')
          outcome.result = {
            document: event.document,
            source: `job ${event.jobId} (${event.consolidated ? 'step3-consolidated' : 'step3'})`,
            report: event.validation?.length
              ? formatValidation(event.validation)
              : event.issues.map((i) => `${i.step}${i.page !== undefined ? ` page ${i.page}` : ''}: ${i.problem}`).join('\n'),
          }
      })

      if (outcome.failure) throw new Error(outcome.failure)
      if (!outcome.result) throw new Error('the run ended without a result')
      const { document, source, report } = outcome.result
      setStatus(report ? `Pipeline finished.\n${report}` : 'Pipeline finished.')
      await paintPipelineDocument(document, source, true, true)
      addAssistantText('Tip: see these nodes on a 3D model of your shop floor with "Nodes in 3D", or open "3D view" for a 3D model of the whole plant drawn from this P&ID.')
      updateRun(() => ({ phase: 'done', finishedAt: Date.now() }))
    } catch (err) {
      updateRun(() => ({ phase: 'failed', finishedAt: Date.now(), error: (err as Error).message }))
      setStatus(`HAZOP pipeline failed: ${(err as Error).message}. Is the agent server running (\`uv run hazop-agent serve\` in agent/)?`)
    } finally {
      setIsBusy(false)
    }
  }, [pdfData, fileName, maxNodes, isBusy, paintPipelineDocument, addAssistantText])

  const handleNodeStatusChange = useCallback(
    (messageId: string, nodeIndex: number, node: ReviewedNode, status: NodeStatus) => {
      setMessages((prev) =>
        prev.map((m) => {
          if (m.id !== messageId || m.kind !== 'nodes') return m
          return { ...m, nodes: m.nodes.map((n, i) => (i === nodeIndex ? { ...n, status } : n)) }
        }),
      )

      const key = `${messageId}:${nodeIndex}`

      if (status === 'rejected') {
        paintedNodes.current.delete(key)
        syncCanvas()
        return
      }

      const dims = pageDims[node.pageIndex]
      if (!dims) {
        console.warn('[pid-viewer] no page dimensions recorded for page', node.pageIndex, '— cannot draw this node')
        return
      }
      const idPrefix = paintedNodeIdPrefix.current.get(key) ?? crypto.randomUUID()
      paintedNodeIdPrefix.current.set(key, idPrefix)
      paintedNodes.current.set(
        key,
        annotationsForNode(node, dims, idPrefix, status === 'accepted' ? 'accepted' : 'pending', node.colorIndex, node.nodeNumber),
      )
      syncCanvas()
    },
    [pageDims, syncCanvas, annotationsForNode],
  )

  const getNodeByKey = useCallback(
    (key: string): ReviewedNode | undefined => {
      const [msgId, nodeIndexStr] = key.split(':')
      const message = messages.find((m) => m.id === msgId)
      return message?.kind === 'nodes' ? message.nodes[Number(nodeIndexStr)] : undefined
    },
    [messages],
  )

  // Every other currently-visible node (excluding the one being merged and
  // anything already rejected), deduplicated by nodeNumber — merging into an
  // already-merged node just points at the same target again.
  const getMergeTargets = useCallback(
    (excludeKey: string): MergeTarget[] => {
      const seen = new Map<number, MergeTarget>()
      for (const m of messages) {
        if (m.kind !== 'nodes') continue
        m.nodes.forEach((n, i) => {
          const key = `${m.id}:${i}`
          if (key === excludeKey || n.status === 'rejected') return
          if (!seen.has(n.nodeNumber)) seen.set(n.nodeNumber, { nodeNumber: n.nodeNumber, colorIndex: n.colorIndex, label: n.label })
        })
      }
      return Array.from(seen.values()).sort((a, b) => a.nodeNumber - b.nodeNumber)
    },
    [messages],
  )

  const handleAnnotationClicked = useCallback(
    (annotation: Annotation | null, isClick: boolean) => {
      const key = annotation && findKeyForAnnotationId(annotation.id)
      if (!isClick || !key) {
        setMergeMenu(null)
        return
      }
      setMergeMenu({ key, x: lastClickPos.current.x, y: lastClickPos.current.y })
    },
    [findKeyForAnnotationId],
  )

  const handleMergeInto = useCallback(
    (sourceKey: string, target: MergeTarget) => {
      const [msgId, nodeIndexStr] = sourceKey.split(':')
      const nodeIndex = Number(nodeIndexStr)
      const node = getNodeByKey(sourceKey)
      if (!node) return

      const dims = pageDims[node.pageIndex]
      if (!dims) {
        console.warn('[pid-viewer] no page dimensions recorded for page', node.pageIndex, '— cannot merge this node')
        return
      }

      const updatedNode: ReviewedNode = {
        ...node,
        colorIndex: target.colorIndex,
        nodeNumber: target.nodeNumber,
        mergedInto: target.nodeNumber,
      }
      setMessages((prev) =>
        prev.map((m) =>
          m.id === msgId && m.kind === 'nodes' ? { ...m, nodes: m.nodes.map((n, i) => (i === nodeIndex ? updatedNode : n)) } : m,
        ),
      )

      const idPrefix = paintedNodeIdPrefix.current.get(sourceKey) ?? crypto.randomUUID()
      paintedNodeIdPrefix.current.set(sourceKey, idPrefix)
      paintedNodes.current.set(
        sourceKey,
        annotationsForNode(
          updatedNode,
          dims,
          idPrefix,
          node.status === 'accepted' ? 'accepted' : 'pending',
          target.colorIndex,
          target.nodeNumber,
        ),
      )
      syncCanvas()
      setMergeMenu(null)
    },
    [getNodeByKey, pageDims, syncCanvas, annotationsForNode],
  )

  // Every node on the cards, for the 3D nodes window.
  const allNodes = useMemo(() => messages.flatMap((m) => (m.kind === 'nodes' ? m.nodes : [])), [messages])

  if (!pdfData)
    return (
      <>
        <UploadScreen
          onFile={handleFile}
          onOpenSaved={handleOpenSaved}
          openingSaved={openingSaved}
          openSavedError={openSavedError}
          onManageBots={() => setBotsOpen(true)}
        />
        {botsOpen && <BotsPanel studyId={null} rightOffset={0} onClose={() => setBotsOpen(false)} onNodesChanged={() => {}} />}
      </>
    )

  return (
    <>
      {/* onMouseDownCapture, not onClick: it needs to fire before InkLayer's
          own stage handlers so the coordinates are ready by the time
          onAnnotationSelected fires in the same interaction. */}
      <div onMouseDownCapture={(e) => (lastClickPos.current = { x: e.clientX, y: e.clientY })}>
        <PdfAnnotator
          // Bumped whenever a node is proposed/accepted/rejected/undone:
          // PdfAnnotator only reads initialAnnotations at mount, so any change
          // means remounting (see canvasAnnotations/syncCanvas above).
          key={annotatorKey}
          title={fileName}
          data={viewerData!}
          locale="en-US"
          user={REVIEWER}
          initialAnnotations={canvasAnnotations}
          // PdfAnnotator computes its internal page-fit scale from this size
          // directly, so it needs a real viewport-based size rather than a
          // percentage of a flex parent (percentages here produced a bad
          // initial scale). The chat panel is fixed-position and overlays on
          // top, so this just needs to leave room for it on the right.
          layoutStyle={{
            width: embedded
              ? chatCollapsed
                ? 'calc(100vw - var(--viewer-sidebar-width, 0px))'
                : `calc(100vw - var(--viewer-sidebar-width, 0px) - ${CHAT_WIDTH_PX}px)`
              : chatCollapsed ? '100vw' : `calc(100vw - ${CHAT_WIDTH_PX}px)`,
            height: embedded ? 'calc(100vh - var(--viewer-top-offset, 0px))' : '100vh',
          }}
          // Our own click-to-merge menu is the only interaction hazop nodes
          // get; InkLayer's native move/resize/delete would otherwise fight
          // it for the same click and could desync from paintedNodes.
          annotationPermissions={{
            can: ({ action, annotation }) => {
              if (!annotation || !findKeyForAnnotationId(annotation.id)) return undefined
              if (action === 'annotation.transform' || action === 'annotation.edit' || action === 'annotation.delete') {
                return false
              }
              return undefined
            },
          }}
          actions={(props) => {
            annotatorApiRef.current = { getAnnotations: props.getAnnotations }
            return (
              <Toolbar
                {...props}
                onRunPipeline={handleRunPipeline}
                onOpenPackage={() => setPackageOpen(true)}
                onOpenBots={() => setBotsOpen(true)}
                onOpenRecommendations={() => setRecsOpen(true)}
                hasStudy={!!studyId}
                onOpen3d={() => setPlant3dOpen(true)}
                onOpenNodes3d={() => setNodes3dOpen(true)}
                is3dBusy={plant3dBusy}
                packageProgress={studyPackage && { provided: studyPackage.checklist.provided, total: studyPackage.checklist.total }}
                isAnalyzing={isBusy}
                onShowProgress={pipelineRun ? () => setPipelineRun((run) => run && { ...run, open: true }) : undefined}
                nodes={chatNodes}
                onJumpToNode={jumpToNode}
                // Viewer width minus the search/comment icons on the header's left.
                maxWidth={`calc(${chatCollapsed ? '100vw' : `100vw - ${CHAT_WIDTH_PX}px`} - var(--viewer-sidebar-width, 0px) - ${TOOLBAR_LEADING_PX}px)`}
              />
            )
          }}
          // These callbacks are the seam this app will hand to the review agent
          // later: every create/update/delete/select event, plus the final saved
          // set, is already surfaced here.
          onLoad={() => console.log('[pid-viewer] loaded', fileName)}
          onSave={(annotations) => console.log('[pid-viewer] saved', annotations)}
          onAnnotationAdded={(a) => console.log('[pid-viewer] annotation added', a)}
          onAnnotationUpdated={(a) => console.log('[pid-viewer] annotation updated', a)}
          onAnnotationDeleted={(id) => console.log('[pid-viewer] annotation deleted', id)}
          onAnnotationSelected={handleAnnotationClicked}
        />
      </div>
      {pipelineRun?.open && (
        <PipelineRunDialog run={pipelineRun} onClose={() => setPipelineRun((run) => run && { ...run, open: false })} />
      )}
      {mergeMenu && (
        <NodeMergeMenu
          x={mergeMenu.x}
          y={mergeMenu.y}
          sourceLabel={`Node ${getNodeByKey(mergeMenu.key)?.nodeNumber ?? '?'}`}
          targets={getMergeTargets(mergeMenu.key)}
          onSelect={(target) => handleMergeInto(mergeMenu.key, target)}
          onOpenWorksheet={() => {
            const node = getNodeByKey(mergeMenu.key)
            if (node) openWorksheet(node)
          }}
          onClose={() => setMergeMenu(null)}
        />
      )}
      <ChatPanel
        messages={messages}
        isSending={isBusy}
        onSend={handleSend}
        onNodeStatusChange={handleNodeStatusChange}
        collapsed={chatCollapsed}
        onToggleCollapsed={() => setChatCollapsed((c) => !c)}
        onOpenWorksheet={openWorksheet}
        worksheetCounts={worksheetCounts}
      />
      {recsOpen && studyId && (
        <RecommendationsModal
          studyId={studyId}
          nodes={reviewedNodes}
          rightOffset={chatCollapsed ? 0 : CHAT_WIDTH_PX}
          onClose={() => setRecsOpen(false)}
          onShow={(node, recommendationId) => {
            setRecsOpen(false)
            openWorksheet(node)
            setWorksheetFocus({ anchor: `recommendations:${recommendationId}`, seq: Date.now() })
          }}
        />
      )}
      {worksheetNode && (
        <HazopWorksheet
          // Remount per node and study, so the worksheet starts in its loading state.
          key={`${studyId}|${worksheetNodeId(worksheetNode)}`}
          node={worksheetNode}
          studyId={studyId}
          rightOffset={chatCollapsed ? 0 : CHAT_WIDTH_PX}
          onClose={() => {
            setWorksheetNode(null)
            setWorksheetFocus(null)
          }}
          allNodes={reviewedNodes}
          focus={worksheetFocus}
          onRowsChanged={handleWorksheetRowsChanged}
          packageMissing={studyPackage ? studyPackage.checklist.missing : null}
          onOpenPackage={() => setPackageOpen(true)}
          readOnly={!canEditWorksheet}
          onSendToAgent={(message, display) => void handleSend(message, display)}
          agentBusy={isBusy}
        />
      )}
      <Plant3DView
        // One per drawing: a new file starts over (and aborts a generation in flight).
        key={studyId ?? 'pending'}
        pdf={pdfData}
        fileName={fileName}
        open={plant3dOpen && !!studyId}
        studyId={studyId}
        rightOffset={chatCollapsed ? 0 : CHAT_WIDTH_PX}
        onClose={closePlant3d}
        onBusyChange={setPlant3dBusy}
      />
      {nodes3dOpen && (
        <Suspense fallback={null}>
          <PlantNodes3D
            key={studyId ?? 'pending'}
            jobId={studyId}
            fileName={fileName}
            nodes={allNodes}
            rightOffset={chatCollapsed ? 0 : CHAT_WIDTH_PX}
            onClose={closeNodes3d}
          />
        </Suspense>
      )}
      {packageOpen && (
        <StudyPackage
          studyId={studyId}
          fileName={fileName}
          rightOffset={chatCollapsed ? 0 : CHAT_WIDTH_PX}
          onClose={() => setPackageOpen(false)}
          onChanged={setStudyPackage}
        />
      )}
      {botsOpen && (
        <BotsPanel
          studyId={studyId}
          rightOffset={chatCollapsed ? 0 : CHAT_WIDTH_PX}
          onClose={() => setBotsOpen(false)}
          onNodesChanged={handleBotNodesChanged}
        />
      )}
    </>
  )
}
