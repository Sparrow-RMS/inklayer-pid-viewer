import { lazy, Suspense, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { PdfAnnotator } from 'inklayer-react'
import { PixelsPerInch } from 'pdfjs-dist'
import 'inklayer-react/style'
import { makeMessageId, type ChatMessage, type NodeStatus, type ProposedNode, type ReviewedNode } from './components/ChatPanel'
import ReviewSidebar, { type NodeFilter, type SidebarTab } from './components/ReviewSidebar'
import NodeMergeMenu, { type MergeTarget } from './components/NodeMergeMenu'
import HazopWorksheet from './components/HazopWorksheet'
import RecommendationsModal from './components/RecommendationsModal'
import StudyPackage from './components/StudyPackage'
import BotsPanel from './components/BotsPanel'
import { installNodeHoverFade } from './lib/nodeHoverFade'
import { backdropClose } from './lib/backdropClose'
import { BOTS_ENABLED, ENGINE_A11Y_PATCH, SHELL_V6 } from './lib/features'
import { patchEngineButtonNames } from './lib/engineA11y'
import Plant3DView from './components/Plant3DView'
import UploadScreen from './components/UploadScreen'
import ActionToast from './design/ActionToast'
import Spinner from './design/Spinner'
import PipelineRunDialog, { type PipelineRun, type Plant3dProgress } from './components/PipelineRunDialog'
import type { HarnessView } from './components/HarnessBody'
// Three.js is only downloaded when the window is first opened.
const PlantNodes3D = lazy(() => import('./components/PlantNodes3D'))
import ViewerToolbar from './components/ViewerToolbar'
import DrawingDock from './components/DrawingDock'
import StageOverlay from './components/StageOverlay'
import { getPackage, type StudyPackage as Package } from './lib/studyApi'
import { getSummary, studyIdFor, worksheetNodeId } from './lib/hazopApi'
import { useWorksheetGeneration } from './lib/useWorksheetGeneration'
import { generatePlant3d } from './lib/plant3dApi'
import { renderFirstPageThumb, renderPdfPagesToImages } from './lib/renderPdfPages'
import { nodeToAnnotation, hazopNodeToAnnotations, type Annotation, type PageDimensions } from './lib/annotationFromNode'
import { pipelineNodesToProposedNodes, isPipelineNodeFile } from './lib/pipelineNodes'
import { followRun, formatValidation, runPipeline, type ActiveRun } from './lib/runPipeline'
import { parseRunEvent } from './lib/runModel'
import { openSavedDrawing, type SavedDrawing, type SavedNodes } from './lib/libraryApi'
import { describeTool, getChatHistory, sendChat } from './lib/chatApi'
import { useRole } from './lib/role'
import { agentFailure } from './lib/agentFailure'
import { cancelHarnessRun, getHarnessRun, getHarnessTrace, matchJobs, runHarness } from './lib/harnessApi'
import { clearZoom, getActiveZoom, isZoomed, onUserNavigate, subscribeZoom, toggleZoom, trackViewer, zoomToRegion, type ZoomRegion } from './lib/viewportZoom'
import { installViewerGestures } from './lib/viewerGestures'
import { nodeRegion } from './lib/nodeRegion'
import { addReasoningItem, toReasoningItem, type ReasoningItem } from './lib/reasoningTimeline'
import { addComment, confirmSavedAnswer, decideCard, estimate, getEntities, getReview, isSendableReviewItem, putAnswer, sendBatch, type AnswerScope, type Box, type ChangeLine, type Entity, type FocusItem, type NodeDrawingPreview, type ReviewState } from './lib/reviewApi'
import { drawNodeRoutePreview, hideOriginalNodeRoutes } from './lib/drawNodeRoutePreview'
import { entitiesInRect } from './lib/selection'
import { useMediaQuery } from './lib/useMediaQuery'
import { clearFocus, droppedNote, flashNode, markZoom, recall, remember, reviewOutcomeCounts, setFocusOverlayCleanup, zoomViewerTo } from './lib/drawingFocus'

import { chatTourSteps, TourContext } from './tour/tourContext'

// Room taken by PdfAnnotator's own header controls left of our toolbar (old layout only).
const TOOLBAR_LEADING_PX = 120

// Docked chat width, at >=1100px. Must match --chat-w in ChatPanel.css. Only dialogs (rightOffset) read it in JS.
const CHAT_WIDTH_PX = 340
const WIDE_QUERY = '(min-width: 1100px)'
// Stage width class for the toolbar (data-w on .ds-stage): 's' (under 520) moves the actions into More. Labels are a container query in ViewerToolbar.css.
const stageClassFor = (w: number) => (w >= 520 ? 'm' : 's')
const NO_CREDITS = 'OpenAI has no credits left on this key. Add credits (platform.openai.com/settings/organization/billing), then run again; the harness run so far was paid for.'

// "N3 Feed line"; pipeline labels already start with their number.
const nodeName = (n?: ReviewedNode) => (!n ? 'Node' : /^N\d+/.test(n.label) ? n.label : `N${n.nodeNumber} ${n.label}`)

export default function App({ embedded = false, active = true, onFileName }: { embedded?: boolean; active?: boolean; onFileName?: (name: string) => void }) {
  // The signed-in person, as the reviewer on the nodes this session paints.
  const { user, canEditWorksheet, isAdmin } = useRole()
  const REVIEWER = useMemo(() => ({ id: user?.id ?? 'unknown', name: user?.name ?? 'Reviewer' }), [user])
  const [pdfData, setPdfData] = useState<ArrayBuffer | null>(null)
  const [fileName, setFileName] = useState('')
  const [chatCollapsed, setChatCollapsed] = useState(false)
  // Below 1100px the chat is an overlay drawer: closed by default, opened only when an action completes (never on run start).
  const [drawerOpen, setDrawerOpen] = useState(false)
  const wideQuery = useMediaQuery(WIDE_QUERY)
  const isWide = !SHELL_V6 || wideQuery
  const tour = useContext(TourContext)
  const tourStep = active ? tour?.step : null
  const tourShowsChat = chatTourSteps.includes(tourStep ?? '')
  const chatIsCollapsed = isWide ? (tourShowsChat ? false : chatCollapsed) : (tourStep ? !tourShowsChat : !drawerOpen)
  const dockW = isWide && !chatIsCollapsed ? CHAT_WIDTH_PX : 0
  const [stageClass, setStageClass] = useState('m')
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [isBusy, setIsBusy] = useState(false)
  // The progress dialog for a fresh (uncached) pipeline run; null for cached runs.
  const [pipelineRun, setPipelineRun] = useState<PipelineRun | null>(null)
  // The run card of a Harness run started here: its steps live in the chat's (hidden) reasoning message `id`.
  const [runThumb, setRunThumb] = useState<{ data: ArrayBuffer; url: string } | null>(null) // the open drawing's first page, for the run card
  const [harnessCard, setHarnessCard] = useState<{ id: string; open: boolean; startedAt: number; finishedAt?: number; fileName: string } | null>(null)
  // The one writer of pipelineRun: a run this viewer started, or one followed after a reload (abort = its stream).
  // A writer that is no longer this one is ignored, so two runs never mix in one dialog.
  const runOwner = useRef<{ runId: string | null; abort?: AbortController } | null>(null)
  useEffect(() => () => runOwner.current?.abort?.abort(), [])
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
  const [nodesVisible, setNodesVisible] = useState(true)
  const nodesVisibleRef = useRef(true)
  const [annotatorReady, setAnnotatorReady] = useState(false)
  const annotatorReadyRef = useRef(false)
  const humanAnnotations = useRef<Annotation[]>([])
  const drawingStage = useRef<HTMLDivElement>(null)
  const drawHost = useRef<HTMLDivElement>(null)
  const [drawingScale, setDrawingScale] = useState('page-fit') // the readout is against the fitted sheet, so the drawing opens fitted (pdf.js's "auto" is wider than the sheet)
  const restoreDrawingScroll = useRef<{ left: number; top: number } | null>(null)
  const [annotatorKey, setAnnotatorKey] = useState(0)
  const annotatorApiRef = useRef<{ getAnnotations: () => Annotation[]; exportToPdf: (fileName?: string) => Promise<void> } | null>(null)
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
  const [cardOn3d, setCardOn3d] = useState(false) // the run card opens on its 3D build (3D view pressed while the run's model is still building)
  const [plant3dBusy, setPlant3dBusy] = useState(false)
  // The 3D model built beside a Workflow run, shown on the run card (the 3D view reuses the page it saves).
  const [runPlant3d, setRunPlant3d] = useState<Plant3dProgress | null>(null)
  const startRunPlant3d = useCallback((pdf: ArrayBuffer, name: string) => {
    let text = ''
    const set = (update: (p: Plant3dProgress) => Plant3dProgress) => setRunPlant3d((p) => (p ? update(p) : p))
    setRunPlant3d({ status: 'running', thoughts: [] })
    generatePlant3d(pdf, name, false, (event) => {
      if (event.type === 'thinking') { text += event.text; set((p) => ({ ...p, thoughts: text.split(/\n{2,}/).map((t) => t.trim()).filter(Boolean) })) }
      else if (event.type === 'progress') set((p) => ({ ...p, chars: event.chars }))
      else if (event.type === 'result') set((p) => ({ ...p, status: 'done' }))
      else if (event.type === 'error') set((p) => ({ ...p, status: 'failed', error: event.message }))
    }).then(() => set((p) => (p.status === 'running' ? { ...p, status: 'done' } : p)), (err: Error) => set((p) => ({ ...p, status: 'failed', error: err.message })))
  }, [])
  const closePlant3d = useCallback(() => setPlant3dOpen(false), [])
  const [nodes3dOpen, setNodes3dOpen] = useState(false)
  const closeNodes3d = useCallback(() => setNodes3dOpen(false), [])
  // "Show its questions and changes": the node the sidebar is narrowed to.
  const [reviewNode, setReviewNode] = useState<ReviewedNode | null>(null)
  // node id -> deviations flagged "needs review", for the badge on the node card.
  const [worksheetFlagged, setWorksheetFlagged] = useState<Record<string, number>>({})
  // Bumped after a review decision or a Generate, so an open worksheet reloads.
  const [worksheetVersion, setWorksheetVersion] = useState(0)
  const [worksheetDeleteError, setWorksheetDeleteError] = useState<string | null>(null)
  // Which run the next "Start a new run" repeats, and which sidebar tab is showing (null: not picked yet).
  const [mode, setMode] = useState<'workflow' | 'harness'>('workflow')
  const [sidebarTab, setSidebarTab] = useState<SidebarTab | null>(null)
  const [manualItem, setManualItem] = useState<string | null>(null) // the open manual-change form's item
  // Harness helpers, defined further down; the open-PDF effect reads them through this ref.
  const openedRef = useRef<{
    restoreHarnessJob: (pdfId: string, isCancelled: () => boolean) => Promise<string>
    reattachHarness: (pdfId: string, isCancelled: () => boolean, busy: { on: boolean }) => Promise<void>
    matchSavedJob: (pdfId: string, openId: string, name: string, data: ArrayBuffer, isCancelled: () => boolean) => Promise<boolean>
    followTrace: (runId: string, isCancelled: () => boolean) => Promise<void>
  }>({ restoreHarnessJob: async (id) => id, reattachHarness: async () => {}, matchSavedJob: async () => false, followTrace: async () => {} })
  /** The saved-job check of the open file, while it is out: true when it opened a saved run. A paid run waits for it. */
  const pendingMatchRef = useRef<Promise<boolean> | null>(null)
  const [checkingRun, setCheckingRun] = useState(false) // a run is waiting for the saved-job check
  const [loadingTrace, setLoadingTrace] = useState(false) // a run's reasoning card is being fetched
  const [opening, setOpening] = useState(false) // the open file's chat, counts and study package are still loading
  const [reviewTried, setReviewTried] = useState<string | null>(null) // the job whose review load has finished, either way
  const [exportError, setExportError] = useState<string | null>(null) // why Export PDF failed, shown as a toast until dismissed
  const [changedFileToast, setChangedFileToast] = useState<string | null>(null) // the open file's name, while its "same name, file has changed" toast shows
  const workflowRunsRef = useRef(0)
  const pdfSessionRef = useRef(0) // bumped on every file change
  const pdfIdRef = useRef<string | null>(null) // the open PDF's own study id (never a harness job)

  // Called wherever the open PDF changes, so nothing from the last drawing lingers.
  const resetWorksheets = useCallback(() => {
    pdfSessionRef.current++ // runs still in flight for the old PDF stop painting
    setIsBusy(false) // the old run no longer blocks this drawing; its finally/cleanup won't clear a newer run's busy
    setRecsOpen(false)
    setStudyId(null)
    setWorksheetNode(null)
    setReviewNode(null)
    setWorksheetDeleteError(null)
    setWorksheetCounts({})
    setWorksheetFlagged({})
    setSidebarTab(null)
    setStudyPackage(null)
    setPackageOpen(false)
    setPlant3dOpen(false)
    setNodes3dOpen(false)
    setManualItem(null) // comment and item ids repeat from job to job
    setMessages((prev) => prev.filter((m) => !(m.kind === 'text' && m.action) && m.kind !== 'reasoning')) // "Run Workflow instead" and the reasoning card belong to the drawing they were made for
    void clearZoom() // the viewer keeps its zoom across drawings otherwise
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

  // Row counts plus "needs review" counts per node (the second is optional: older servers lack it).
  const loadWorksheetCounts = useCallback(async (id: string, isCancelled: () => boolean = () => false) => {
    const [counts, flagged] = await Promise.all([getSummary(id), getSummary(id, true).catch(() => ({}))])
    if (isCancelled()) return
    setWorksheetCounts(counts)
    setWorksheetFlagged(flagged)
  }, [])
  const studyIdRef = useRef(studyId)
  useEffect(() => {
    studyIdRef.current = studyId
  }, [studyId])
  const refreshWorksheetCounts = useCallback(() => {
    setWorksheetVersion((v) => v + 1)
    if (studyId) loadWorksheetCounts(studyId, () => studyIdRef.current !== studyId).catch(() => {})
  }, [studyId, loadWorksheetCounts])
  const worksheetGeneration = useWorksheetGeneration(studyId, refreshWorksheetCounts)

  useEffect(() => {
    if (!pdfData) return
    let cancelled = false
    const reattach = { on: false } // set only by this effect's own reattach loop
    // A paid run waits on this from the moment the file opens, not only once the check is out: settled when the check ends (true: it opened a saved run).
    let settle!: (opened: boolean) => void
    const gate = new Promise<boolean>((resolve) => (settle = resolve))
    pendingMatchRef.current = gate
    void gate.finally(() => { if (pendingMatchRef.current === gate) pendingMatchRef.current = null }) // a later run is deliberate
    void (async () => {
      setOpening(true)
      const pdfId = await studyIdFor(fileName, pdfData)
      if (cancelled) return
      pdfIdRef.current = pdfId
      // A drawing opened from Recent is never swapped for another job and never runs the match.
      const fromLibrary = savedStudyId.current !== null
      const id = fromLibrary ? savedStudyId.current! : await openedRef.current.restoreHarnessJob(pdfId, () => cancelled)
      if (cancelled) return
      setStudyId(id)
      if (!fromLibrary) void openedRef.current.reattachHarness(pdfId, () => cancelled, reattach)
      const traceRun = recall(`harnessTrace:${pdfId}`) // the last run of this file: its reasoning card comes back (from Recent only when it is that run's job)
      if (traceRun && (!fromLibrary || recall(`harnessTraceJob:${pdfId}`) === id)) void openedRef.current.followTrace(traceRun, () => cancelled)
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
        await loadWorksheetCounts(id, () => cancelled)
      } catch (err) {
        console.warn('[pid-viewer] could not load HAZOP worksheet counts', err)
      }
      try {
        const pkg = await getPackage(id)
        if (!cancelled) setStudyPackage(pkg)
      } catch (err) {
        console.warn('[pid-viewer] could not load the study package', err)
      }
      if (!cancelled) setOpening(false) // same tick as setStudyPackage: one render, not two (a re-render closes the open dock menu)
      // Last and in the background: the drawing is already open. Never blocks, never fails the open.
      if (!fromLibrary) settle(await openedRef.current.matchSavedJob(pdfId, id, fileName, pdfData, () => cancelled))
    })().finally(() => {
      settle(false) // no check to wait for (from Recent, cancelled or failed)
      if (!cancelled) setOpening(false) // also when the open fails
    })
    return () => {
      cancelled = true
      settle(false)
      setOpening(false)
      setChangedFileToast(null)
      if (reattach.on) setIsBusy(false)
    }
  }, [pdfData, fileName, loadWorksheetCounts])

  const handleWorksheetRowsChanged = useCallback((nodeId: string, count: number, flagged: number) => {
    setWorksheetCounts((prev) => (prev[nodeId] === count ? prev : { ...prev, [nodeId]: count }))
    setWorksheetFlagged((prev) => ((prev[nodeId] ?? 0) === flagged ? prev : { ...prev, [nodeId]: flagged }))
  }, [])

  const openWorksheet = useCallback((node: ReviewedNode) => {
    setMergeMenu(null)
    clearFocus() // a card's boxes on the drawing would show through the worksheet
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

  // Node chips and shapes fade while hovered so the drawing behind shows (one delegated listener; survives repaints).
  useEffect(() => {
    const host = drawingStage.current
    if (!annotatorReady || !host) return
    return installNodeHoverFade(host, (id) => !!findKeyForAnnotationId(id))
  }, [annotatorReady, annotatorKey, findKeyForAnnotationId])

  // Re-derives canvasAnnotations from paintedNodes + whatever the human has
  // drawn by hand (identified by id NOT being one of ours, so we don't
  // double-count our own shapes), then remounts to show it. `dropId` leaves
  // out one hand-drawn shape (the selection rectangle).
  const syncCanvas = useCallback((dropId?: string) => {
    clearFocus()
    void clearZoom({ animate: false }) // the remount below resets the viewer: a label for a zoom that is gone would lie
    const annotations = annotatorReadyRef.current
      ? annotatorApiRef.current?.getAnnotations() ?? humanAnnotations.current
      : humanAnnotations.current
    humanAnnotations.current = annotations.filter(
      (a) => !findKeyForAnnotationId(a.id) && !retiredNodeIds.current.has(a.id) && a.id !== dropId,
    )
    annotatorReadyRef.current = false
    setAnnotatorReady(false)
    const nodes = nodesVisibleRef.current ? Array.from(paintedNodes.current.values()).flat() : []
    setCanvasAnnotations([...humanAnnotations.current, ...nodes])
    setAnnotatorKey((k) => k + 1)
  }, [findKeyForAnnotationId])

  const toggleDrawingNodes = async () => {
    if (!annotatorReadyRef.current) return
    // The zoom's padding and scale are not the user's view: drop them before reading the scroll and scale to restore.
    if (isZoomed()) await clearZoom({ animate: false })
    if (!annotatorReadyRef.current) return // a second click got in while the zoom was being cleared
    const viewer = drawingStage.current?.querySelector<HTMLElement>('.pdfViewer')
    const scroller = viewer?.parentElement
    if (viewer && scroller) {
      restoreDrawingScroll.current = { left: scroller.scrollLeft, top: scroller.scrollTop }
      const cssScale = Number.parseFloat(getComputedStyle(viewer).getPropertyValue('--scale-factor'))
      if (cssScale > 0) setDrawingScale(String(cssScale / PixelsPerInch.PDF_TO_CSS_UNITS))
    }
    const nextVisible = !nodesVisibleRef.current
    nodesVisibleRef.current = nextVisible
    setNodesVisible(nextVisible)
    setMergeMenu(null)
    syncCanvas()
  }

  const handleDrawingLoaded = () => {
    const viewer = drawingStage.current?.querySelector<HTMLElement>('.pdfViewer')
    if (!viewer) return
    const position = restoreDrawingScroll.current
    const scroller = viewer.parentElement
    const started = performance.now()
    let settledSince = started
    const finish = (now: number) => {
      if (!viewer.isConnected) return
      if (position && scroller) {
        // PDF.js can initialize annotations before its final page sizes and scale.
        const moved = Math.abs(scroller.scrollTop - position.top) > 2
          || Math.abs(scroller.scrollLeft - position.left) > 2
        if (moved) {
          scroller.scrollTo({ ...position, behavior: 'instant' })
          settledSince = now
        }
        if (now - started < 1200 && now - settledSince < 250) {
          window.requestAnimationFrame(finish)
          return
        }
        restoreDrawingScroll.current = null
      }
      annotatorReadyRef.current = true
      setAnnotatorReady(true)
    }
    window.requestAnimationFrame(finish)
  }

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
    // A followed run belongs to the upload screen: its dialog doesn't carry over to this drawing.
    if (runOwner.current?.abort) {
      runOwner.current.abort.abort()
      runOwner.current = null
      setPipelineRun(null)
    }
    file.arrayBuffer().then((buf) => {
      savedStudyId.current = typeof jobId === 'string' ? jobId : null
      resetWorksheets()
      // Nothing painted on the last drawing belongs on this one.
      clearPaintedNodes()
      nodesVisibleRef.current = true
      setNodesVisible(true)
      annotatorReadyRef.current = false
      setAnnotatorReady(false)
      humanAnnotations.current = []
      restoreDrawingScroll.current = null
      setDrawingScale('auto')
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
    const node = reviewedNodes.find((n) => n.nodeNumber === nodeNumber)
    if (node) void zoomToRegion(nodeRegion(node)) // the Nodes menu shares the dock's active node
    setChatCollapsed(false)
    setDrawerOpen(true)
    setSidebarTab('chat') // the node cards live on the Chat tab
    // After the panel has had a render to open.
    setTimeout(() => {
      const cards = document.querySelectorAll(`[data-node-number="${nodeNumber}"]`)
      cards[cards.length - 1]?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }, 0)
  }, [reviewedNodes])

  const addAssistantText = useCallback((text: string, action?: { label: string; onClick: () => void; open?: boolean }, display?: string) => {
    setMessages((prev) => [...prev, { id: makeMessageId(), role: 'assistant', kind: 'text', text, ...(action && { action }), ...(display && { display }) }])
  }, [])

  // A failure reads as an alert; an out-of-credits one gets a friendly line first, with the raw message folded under it.
  const addAssistantError = useCallback((text: string, action?: { label: string; onClick: () => void }) => {
    const noCredits = /insufficient_quota|credit_balance_exhausted|429[\s\S]*no credits/i.test(text)
    setMessages((prev) => [...prev, {
      id: makeMessageId(), role: 'assistant', kind: 'text', tone: 'error', text: noCredits ? NO_CREDITS : text, ...(noCredits && { detail: text }), ...(action && { action }),
    }])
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
      if (studyId) loadWorksheetCounts(studyId).catch(() => {})
    },
    [paintPipelineDocument, studyId, loadWorksheetCounts],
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
            loadWorksheetCounts(threadId).catch(() => {})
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
        else reply(`The assistant couldn't answer. ${agentFailure(err)}`)
      } finally {
        setIsBusy(false)
      }
    },
    [studyId, paintPipelineDocument, addAssistantText, loadWorksheetCounts],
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
    runOwner.current?.abort?.abort()
    const owner: NonNullable<typeof runOwner.current> = { runId: null }
    runOwner.current = owner
    setPipelineRun(null)
    setRunPlant3d(null)
    const updateRun = (update: (run: PipelineRun) => Partial<PipelineRun>) => {
      if (runOwner.current === owner) setPipelineRun((run) => (run ? { ...run, ...update(run) } : run))
    }

    try {
      const outcome: { result?: { document: unknown; source: string; report: string }; failure?: string } = {}
      await runPipeline(pdfData.slice(0), fileName, maxNodes, (event) => {
        const runEvent = parseRunEvent(event, Date.now())
        if (event.type === 'queued') {
          owner.runId = event.runId
          setStatus(event.ahead
            ? `Queued: ${event.ahead} of your organisation's run${event.ahead === 1 ? '' : 's'} ahead. It starts on its own; you can keep working.`
            : 'Queued: waiting for a free slot. It starts on its own; you can keep working.')
        } else if (event.type === 'started') {
          setStatus('Starting the HAZOP pipeline…')
        } else if (event.type === 'run') {
          if (!event.cached && runOwner.current === owner) {
            startRunPlant3d(pdfData, fileName)
            setPipelineRun({ open: true, phase: 'running', startedAt: Date.now(), events: runEvent ? [runEvent] : [], fileName, runId: owner.runId ?? undefined, consolidating: maxNodes !== null })
          }
        } else if (event.type === 'progress') {
          setStatus(`Pipeline running… ${event.message.trim()}`)
        } else if (event.type === 'step') {
          setStatus(`Pipeline running… ${event.step} ${event.status}`)
        } else if (event.type === 'error') outcome.failure = event.message
        else if (event.type === 'result')
          outcome.result = {
            document: event.document,
            source: `job ${event.jobId} (${event.consolidated ? 'step3-consolidated' : 'step3'})`,
            report: event.validation?.length
              ? formatValidation(event.validation)
              : event.issues.map((i) => `${i.step}${i.page !== undefined ? ` page ${i.page}` : ''}: ${i.problem}`).join('\n'),
          }
        if (runEvent && event.type !== 'run') updateRun((run) => ({ events: [...run.events, runEvent] }))
      })

      if (outcome.failure) throw new Error(outcome.failure)
      if (!outcome.result) throw new Error('the run ended without a result')
      const { document, source, report } = outcome.result
      setStatus(report ? `Pipeline finished.\n${report}` : 'Pipeline finished.')
      await paintPipelineDocument(document, source, true, true)
      setDrawerOpen(true) // the run is done: show its nodes (below 1100px the chat is a drawer)
      addAssistantText('Tip: see these nodes on a 3D model of your shop floor with "Nodes in 3D", or open "3D view" for a 3D model of the whole plant drawn from this P&ID.')
      updateRun(() => ({ phase: 'done', finishedAt: Date.now() }))
    } catch (err) {
      updateRun(() => ({ phase: 'failed', finishedAt: Date.now(), error: (err as Error).message }))
      setStatus(`HAZOP pipeline failed: ${agentFailure(err)}`)
    } finally {
      setIsBusy(false)
    }
  }, [pdfData, fileName, maxNodes, isBusy, paintPipelineDocument, addAssistantText, startRunPlant3d])

  // Harness runs. Harness jobs are named `<pdf job id>-h<stamp>`, so the PDF's
  // own study id can't find them: the last one is remembered per PDF.
  const runWorkflowRef = useRef<() => Promise<void>>(async () => {})
  // Workflow files its job under the PDF's own id, so leave any harness job first.
  const runWorkflow = useCallback(async () => {
    if (!pdfData || isBusy || !isAdmin) return // it will not run, so nothing below may change
    workflowRunsRef.current++ // a restore still loading must not paint over this session
    setMode('workflow')
    const pdfId = pdfIdRef.current
    if (pdfId) {
      remember(`harnessJob:${pdfId}`, null)
      remember(`harnessTrace:${pdfId}`, null)
      remember(`harnessTraceJob:${pdfId}`, null)
      remember(`workflowChosen:${pdfId}`, '1') // reopening must not swap in the saved harness job again (see matchSavedJob)
      setStudyId(pdfId)
    }
    await handleRunPipeline()
  }, [pdfData, isBusy, isAdmin, handleRunPipeline])
  useEffect(() => {
    runWorkflowRef.current = runWorkflow
  }, [runWorkflow])
  const paintHarnessJob = useCallback(
    async (jobId: string, isCancelled: () => boolean = () => false) => {
      const review = await getReview(jobId) // nothing changes unless the job loads
      if (isCancelled()) return
      setStudyId(jobId)
      loadWorksheetCounts(jobId, isCancelled).catch(() => {})
      getPackage(jobId).then((p) => !isCancelled() && setStudyPackage(p), () => {})
      await paintPipelineDocument(review.effectiveNodes, 'the harness run', true, true)
    },
    [paintPipelineDocument, loadWorksheetCounts],
  )
  const harnessEnded = useCallback(
    async (pdfId: string, jobId: string, message: string, isCancelled: () => boolean = () => false) => {
      remember(`harnessRun:${pdfId}`, null) // keys are per PDF, so these hold even when another PDF is open
      remember(`harnessJob:${pdfId}`, jobId)
      remember(`harnessTraceJob:${pdfId}`, jobId) // the job of the run in harnessTrace (a later run overwrites the trace id, not the job)
      remember(`workflowChosen:${pdfId}`, null)
      if (isCancelled()) return
      workflowRunsRef.current++ // a saved-job match still in flight must not paint over this newer job
      addAssistantText(message)
      try {
        await paintHarnessJob(jobId, isCancelled)
        if (!isCancelled()) setDrawerOpen(true)
      } catch (err) {
        if (!isCancelled()) addAssistantText(`The harness run finished (job ${jobId}) but its nodes couldn't be loaded: ${(err as Error).message}`)
      }
    },
    [addAssistantText, paintHarnessJob],
  )

  // Follow mode: the viewer goes to each new zoom of a live run until the user zooms, pans, clicks a chip or presses Fit sheet / Esc.
  const followRef = useRef(false)
  useEffect(() => {
    const stop = () => { followRef.current = false }
    let zoomed = getActiveZoom() !== null
    const off = subscribeZoom(() => { // the zoom went away without us: Fit sheet or Esc
      const now = getActiveZoom() !== null
      if (zoomed && !now) stop()
      zoomed = now
    })
    const offNavigate = onUserNavigate(stop)
    return () => { off(); offNavigate() }
  }, [])
  /** When a run ends, fit the page again if the viewer was still following it. */
  const endFollow = useCallback(() => { if (followRef.current && getActiveZoom()) void clearZoom() }, [])
  const handleZoomPoint = useCallback((zoom: ZoomRegion) => {
    followRef.current = false
    void toggleZoom({ id: zoom.id, label: zoom.label, page: zoom.page, bbox: zoom.bbox })
  }, [])
  /** A node chip in the chat, a dock button or a box label: fly to the node, or back to the sheet when it is the one shown. */
  const showNode = useCallback((node: ReviewedNode) => {
    followRef.current = false
    setMergeMenu(null)
    void toggleZoom(nodeRegion(node))
  }, [])
  // The live zoom readout, the user's scrolls and the touch and key handlers (the drawing is rebuilt on every node change: attach again each time).
  useEffect(() => installViewerGestures(), [])
  useEffect(() => {
    if (!annotatorReady) return
    if (drawingScale === 'page-fit') void clearZoom({ animate: false }) // the opening view lands on exactly the fitted sheet the readout counts from
    return trackViewer()
  }, [annotatorReady, annotatorKey]) // eslint-disable-line react-hooks/exhaustive-deps -- drawingScale is only read at the moment the drawing is (re)built

  // The card of a recorded run, rebuilt from its trace; polled while it is still running.
  const followTrace = useCallback(async (runId: string, isCancelled: () => boolean, messageId = `reasoning-${runId}`) => {
    const status = { running: 'running', done: 'done', cancelled: 'stopped', failed: 'failed' } as const
    let first = true
    let failures = 0
    let over = false // the run has ended: the next failure is the last
    setLoadingTrace(true)
    try {
      for (;;) {
        try {
          const trace = await getHarnessTrace(runId)
          if (isCancelled()) return
          failures = 0
          const run = {
            runId,
            items: trace.events.reduce<ReasoningItem[]>((items, e) => addReasoningItem(items, toReasoningItem(e)), []),
            status: status[trace.status],
            answer: trace.answer,
            elapsedS: trace.elapsedS,
            costUsd: trace.costUsd,
          }
          setMessages((prev) => prev.some((m) => m.id === messageId)
            ? prev.map((m) => (m.id === messageId && m.kind === 'reasoning' ? { ...m, ...run } : m))
            : [...prev, { id: messageId, role: 'assistant', kind: 'reasoning', ...run }])
          if (first) setLoadingTrace(false)
          first = false
          if (trace.status !== 'running') return endFollow()
        } catch (err) {
          // /trace is 404 until the run has written its first event, and networks blip: "not yet" while the run goes on.
          console.warn('[pid-viewer] could not load the reasoning of the run (yet)', err)
          if (isCancelled()) return
          const ran = await getHarnessRun(runId).catch(() => null)
          if (isCancelled()) return
          if (ran && ran.status !== 'running') {
            if (over) { // the run is over and still no trace: end the card the stream left open
              setMessages((prev) => prev.map((m) => (m.id === messageId && m.kind === 'reasoning' ? { ...m, status: status[ran.status], elapsedS: ran.elapsedS, costUsd: ran.costUsd } : m)))
              return endFollow()
            }
            over = true
          }
          failures++
        }
        await new Promise((r) => setTimeout(r, failures ? Math.min(3000 * failures, 10_000) : 3000))
        if (isCancelled()) return
      }
    } finally {
      if (first) setLoadingTrace(false)
    }
  }, [endFollow])
  const stopRun = useCallback((runId: string) => {
    cancelHarnessRun(runId).catch((err: Error) => addAssistantError(`Couldn't stop the harness run: ${err.message}`))
  }, [addAssistantError])

  useEffect(() => {
    if (!pipelineRun?.open || pipelineRun.followed || !pdfData || runThumb?.data === pdfData) return
    let stale = false
    renderFirstPageThumb(pdfData).then((url) => { if (!stale) setRunThumb({ data: pdfData, url }) }, () => {}) // no picture is fine
    return () => { stale = true }
  }, [pipelineRun?.open, pipelineRun?.followed, pdfData, runThumb])

  const handleRunHarness = useCallback(async () => {
    if (!pdfData || isBusy) return
    setIsBusy(true)
    setMode('harness')
    setChatCollapsed(false)
    setPipelineRun(null)
    const pending = pendingMatchRef.current // the file may already have a run: never start a paid one before the check is back
    if (pending) {
      setSidebarTab('chat') // the status line lives in the Chat tab
      setCheckingRun(true)
      const opened = await pending.finally(() => setCheckingRun(false))
      if (opened) return void setIsBusy(false) // the saved run is open instead (matchSavedJob said so in the chat)
    }
    const session = pdfSessionRef.current
    const gone = () => pdfSessionRef.current !== session // another file was opened: the run goes on, just don't paint it
    const pdfId = await studyIdFor(fileName, pdfData)
    remember(`workflowChosen:${pdfId}`, null)
    const reasoningId = makeMessageId() // one card for the whole run, updated in place
    const setReasoning = (update: (m: Extract<ChatMessage, { kind: 'reasoning' }>) => Partial<Extract<ChatMessage, { kind: 'reasoning' }>>) =>
      setMessages((prev) => prev.map((m) => (m.id === reasoningId && m.kind === 'reasoning' ? { ...m, ...update(m) } : m)))
    setMessages((prev) => [...prev, { id: reasoningId, role: 'assistant', kind: 'reasoning', runId: '', items: [], status: 'running', cardOnly: true }])
    setHarnessCard({ id: reasoningId, open: true, startedAt: Date.now(), fileName })
    const openCard = () => setHarnessCard((c) => c && { ...c, open: true })
    addAssistantText('Running the Harness agent. Progress is in the run card.', { label: 'View progress', onClick: openCard, open: true })
    let stepCount = 0
    let last = { elapsedS: 0, costUsd: 0 }
    let answer = ''
    let ended = false
    let failed = false
    let stopped = false
    let traced = false // the stream dropped: the trace poll owns the card's end state
    try {
      await runHarness(pdfData.slice(0), fileName, (event) => {
        if (event.type === 'started') {
          remember(`harnessRun:${pdfId}`, event.runId)
          remember(`harnessTraceJob:${pdfId}`, null) // this run has no job yet
          remember(`harnessTrace:${pdfId}`, event.runId) // kept after the run ends: reopening the file brings its card back
          setReasoning(() => ({ runId: event.runId }))
        } else if (event.type === 'progress') {
          last = { elapsedS: event.elapsedS, costUsd: event.costUsd }
          if (event.message) setReasoning(() => ({ thinking: event.message }))
        } else if (event.type === 'step' || event.type === 'zoom') {
          if (gone()) return
          const item = toReasoningItem(event)
          if (event.type === 'step') stepCount++
          setReasoning((m) => ({ items: addReasoningItem(m.items, item) })) // the run card shows these; the drawing never moves during a run
        } else if (event.type === 'result') {
          ended = true
          answer = event.answer ?? ''
          addAssistantText(`The Harness run finished: ${stepCount} agent step${stepCount === 1 ? '' : 's'}. The nodes follow.`, { label: 'View run', onClick: openCard, open: true })
          void harnessEnded(pdfId, event.jobId, event.message, gone)
        } else if (event.type === 'cancelled') {
          ended = stopped = true
          remember(`harnessRun:${pdfId}`, null)
        } else if (event.type === 'error') {
          ended = true
          remember(`harnessRun:${pdfId}`, null)
          if (gone()) return
          failed = true
          setReasoning(() => ({ error: event.message }))
          addAssistantError(event.message)
          if (event.offerWorkflow)
            addAssistantText('The normal pipeline can run on this drawing instead.', { label: 'Run Workflow instead', onClick: () => void runWorkflowRef.current() })
        }
      })
      if (!ended && !gone()) {
        const runId = recall(`harnessRun:${pdfId}`)
        if (!runId) { // the stream dropped before `started`: there is no run id to poll
          failed = true
          addAssistantError('Lost the connection before the harness run reported in, so it can not be followed from here. It may still be running on the server: check the agent server, and wait before starting another run (a second run is paid again).')
        } else {
          addAssistantText('Lost the harness progress stream. Checking on the run…')
          traced = true
          void followTrace(runId, gone, reasoningId)
          await openedRef.current.reattachHarness(pdfId, gone, { on: false }) // via the ref: reattachHarness is defined below
        }
      }
    } catch (err) {
      if (!gone()) {
        const status = (err as { status?: number }).status
        failed = true
        addAssistantError(status ? `The harness didn't start: ${(err as Error).message}` : `The harness isn't reachable: ${(err as Error).message}`)
      }
    } finally {
      if (!traced) {
        setReasoning(() => ({ status: failed ? 'failed' : stopped ? 'stopped' : 'done', answer, elapsedS: last.elapsedS, costUsd: last.costUsd }))
        if (!gone()) {
          endFollow()
          setHarnessCard((c) => c && { ...c, finishedAt: Date.now() })
          if (stopped || failed) addAssistantText(`The Harness run ${stopped ? 'was stopped' : 'failed'}. The steps so far are kept in the run card.`, { label: 'View run', onClick: openCard, open: true })
        }
      }
      if (!gone()) setIsBusy(false) // a newer drawing owns the busy flag now
    }
  }, [pdfData, fileName, isBusy, addAssistantText, addAssistantError, harnessEnded, followTrace, endFollow])

  const onRun = mode === 'harness' ? handleRunHarness : runWorkflow

  // On opening a PDF: the remembered harness job replaces the PDF's own study
  // id when it still loads; returns the id to use.
  const restoreHarnessJob = useCallback(
    async (pdfId: string, isCancelled: () => boolean) => {
      const job = recall(`harnessJob:${pdfId}`)
      if (!job) return pdfId
      const started = workflowRunsRef.current
      const stale = () => isCancelled() || workflowRunsRef.current !== started
      try {
        await paintHarnessJob(job, stale)
        return stale() ? pdfId : job
      } catch {
        return pdfId
      }
    },
    [paintHarnessJob],
  )

  // After opening a PDF whose own study id has no remembered harness job: is this file (or its drawing,
  // under another name) already a saved job? Then open that job. Same name but changed content: offer a new run.
  const matchSavedJob = useCallback(
    async (pdfId: string, openId: string, name: string, data: ArrayBuffer, isCancelled: () => boolean) => {
      if (openId !== pdfId || recall(`workflowChosen:${pdfId}`)) return false // a remembered run of this very file is open, or the user chose Workflow for it
      const started = workflowRunsRef.current
      const stale = () => isCancelled() || workflowRunsRef.current !== started
      try {
        const match = await matchJobs(data, name)
        if (stale()) return false
        const job = match.exact ?? match.content
        if (job) {
          await paintHarnessJob(job, stale)
          if (stale()) return false
          remember(`harnessJob:${pdfId}`, job)
          addAssistantText(match.exact ? `Matched saved job ${job}: this file was run before.` : `Matched saved job ${job} by content (file name differs).`)
          return true
        } else if (match.sameName.length) setChangedFileToast(name)
      } catch (err) {
        console.warn('[pid-viewer] could not match this file to a saved job', err)
      }
      return false
    },
    [paintHarnessJob, addAssistantText],
  )

  // A run started before a reload: show it and poll until it ends.
  const reattachHarness = useCallback(
    async (pdfId: string, isCancelled: () => boolean, busy: { on: boolean }) => {
      const runId = recall(`harnessRun:${pdfId}`)
      if (!runId) return
      try {
        let run = await getHarnessRun(runId)
        if (run.status === 'running') {
          busy.on = true
          setIsBusy(true)
          addAssistantText('A harness run is still going…')
          while (run.status === 'running') {
            await new Promise((r) => setTimeout(r, 5000))
            if (isCancelled()) return
            run = await getHarnessRun(runId)
          }
        }
        if (isCancelled()) return
        if (run.status === 'done' && run.jobId) await harnessEnded(pdfId, run.jobId, run.message, isCancelled)
        else {
          remember(`harnessRun:${pdfId}`, null)
          if (run.status !== 'cancelled') addAssistantText(run.message) // the card says Stopped
        }
      } catch (err) {
        addAssistantText(`Couldn't check the earlier harness run: ${(err as Error).message}`)
      } finally {
        if (busy.on && !isCancelled()) setIsBusy(false)
        busy.on = false
      }
    },
    [addAssistantText, harnessEnded],
  )
  useEffect(() => {
    // A page that has just opened shows its run's card without following it.
    openedRef.current = { restoreHarnessJob, reattachHarness, matchSavedJob, followTrace: (runId, isCancelled) => { followRef.current = false; return followTrace(runId, isCancelled) } }
  }, [restoreHarnessJob, reattachHarness, matchSavedJob, followTrace])

  // The open-questions review of a harness job. Tagged with its job so a
  // review still showing from the last job is never taken for this one's.
  const [loadedReview, setLoadedReview] = useState<{ jobId: string; state: ReviewState; entities: Entity[] } | null>(null)
  const review = loadedReview && loadedReview.jobId === studyId ? loadedReview : null
  const reviewLoading = !!studyId && studyId !== pdfIdRef.current && reviewTried !== studyId // harness jobs only, like the effect below
  const reviewSending = useRef(false)
  const answerQueue = useRef<Promise<void>>(Promise.resolve())
  const answerErrors = useRef(new Set<string>())
  const [estimateUsd, setEstimateUsd] = useState<number | null>(null)
  // "Ask about selection" mode and its current selection, tagged with the job like the review.
  const [selectState, setSelectState] = useState<{ jobId: string; selection: { ids: string[]; rect: Box } | null } | null>(null)
  const selecting = !!studyId && selectState?.jobId === studyId
  const selection = selecting ? selectState!.selection : null
  const setSelection = useCallback(
    (s: { ids: string[]; rect: Box } | null) => setSelectState((prev) => prev && { ...prev, selection: s }),
    [],
  )
  const setSelecting = useCallback((on: boolean) => setSelectState(on && studyId ? { jobId: studyId, selection: null } : null), [studyId])
  const reviewDoneJobs = useRef(new Set<string>()) // "review complete" is posted once per job
  useEffect(() => {
    clearFocus()
    // Harness jobs only: GET /review seeds review items on the server, and a
    // workflow job (the PDF's own id) has no harness questions to review.
    if (!studyId || studyId === pdfIdRef.current) return
    let cancelled = false
    Promise.all([getReview(studyId), getEntities(studyId)]).then(
      ([state, entities]) => {
        if (cancelled) return
        setLoadedReview({ jobId: studyId, state, entities })
        setReviewTried(studyId)
      },
      (err) => {
        console.warn('[pid-viewer] no review for job', studyId, err) // 404 etc.: no accordion
        if (!cancelled) setReviewTried(studyId)
      },
    )
    return () => {
      cancelled = true
    }
  }, [studyId])

  const reloadReview = useCallback(async (jobId: string) => {
    try {
      const state = await getReview(jobId)
      setLoadedReview((prev) => (prev?.jobId === jobId ? { ...prev, state } : prev))
    } catch (err) {
      console.warn('[pid-viewer] could not reload the review', err)
    }
  }, [])

  const runningReview = review?.state.batches.some(b => b.status === 'running') ?? false
  useEffect(() => {
    if (!runningReview || !studyId) return
    const timer = window.setInterval(() => void reloadReview(studyId), 5000)
    return () => window.clearInterval(timer)
  }, [runningReview, studyId, reloadReview])

  useEffect(() => {
    if (!review || review.state.openCount > 0 || reviewDoneJobs.current.has(review.jobId)) return
    reviewDoneJobs.current.add(review.jobId)
    addAssistantText('The review is complete: no open questions.')
  }, [review, addAssistantText])

  // The cost of the next send, refetched (debounced) whenever the review changes.
  const reviewState = review?.state
  useEffect(() => {
    if (!reviewState || !studyId) return
    const timer = window.setTimeout(() => estimate(studyId).then((e) => setEstimateUsd(e.usd), () => setEstimateUsd(null)), 600)
    return () => window.clearTimeout(timer)
  }, [reviewState, studyId])

  const handleAnswer = useCallback(async (itemId: string, answer: string, dontKnow: boolean, answerScope?: AnswerScope) => {
    if (!studyId) throw new Error('Open a drawing first.')
    const job = studyId
    const run = answerQueue.current.then(async () => {
      await putAnswer(job, itemId, answer, dontKnow, answerScope)
      answerErrors.current.delete(`${job}:${itemId}`)
      await reloadReview(job)
    })
    // The queue itself never rejects (a later write still runs); the caller gets `run` and shows its error on the row.
    answerQueue.current = run.catch(err => {
      answerErrors.current.add(`${job}:${itemId}`)
      addAssistantText(`Couldn't save the answer to ${itemId}: ${(err as Error).message}. Edit the answer again to retry.`)
    })
    return run
  }, [studyId, addAssistantText, reloadReview])

  const handleReuse = useCallback(async (itemId: string, fromQuestionId: string, version: string) => {
    if (!studyId) return null
    const job = studyId
    const result = answerQueue.current.then(() => confirmSavedAnswer(job, itemId, fromQuestionId, version))
    answerQueue.current = result.then(() => { answerErrors.current.delete(`${job}:${itemId}`) }, () => {})
    try {
      return await result
    } catch (err) {
      addAssistantText(`Couldn't reuse the saved answer for ${itemId}: ${(err as Error).message}`)
      return null
    } finally {
      await reloadReview(job)
    }
  }, [studyId, addAssistantText, reloadReview])

  const handleReviewSend = useCallback(async () => {
    if (!studyId || reviewSending.current) return
    reviewSending.current = true
    const job = studyId
    try {
      await answerQueue.current
      if ([...answerErrors.current].some(key => key.startsWith(`${job}:`))) throw new Error('An answer was not saved. Edit it again before sending.')
      const batchId = crypto.randomUUID()
      const current = await getReview(job)
      const count = current.items.filter(isSendableReviewItem).length
      if (!count) { addAssistantText('There are no answers ready to send.'); return }
      console.info('[pid-viewer] send estimate (usd)', estimateUsd) // the cost goes to the log, not the sidebar
      setMessages(prev => [...prev, { id: makeMessageId(), role: 'user', kind: 'text', text: `Sent ${count} answer${count === 1 ? '' : 's'}` }])
      try { localStorage.setItem(`review-batch:${job}`, batchId) } catch { /* recovery is unavailable */ }
      let finished = false
      await sendBatch(job, batchId, event => {
        if (event.type === 'error') { try { localStorage.removeItem(`review-batch:${job}`) } catch { /* storage is optional */ }; throw new Error(event.message) }
        if (event.type === 'done') {
          if (event.batch.status === 'failed') { try { localStorage.removeItem(`review-batch:${job}`) } catch { /* storage is optional */ }; throw new Error(event.batch.error || 'The review pass failed') }
          finished = true
          try { localStorage.removeItem(`review-batch:${job}`) } catch { /* storage is optional */ }
          addAssistantText(`Done. ${reviewOutcomeCounts(event.cards)}${droppedNote(event.batch.dropped ?? [])}.`)
        }
      })
      if (!finished) addAssistantText('The connection ended before the result arrived. Reopen this drawing to recover the saved review.')
    } catch (err) {
      addAssistantText(`Couldn't send the review: ${(err as Error).message}`)
      throw err // the send bar shows it too
    } finally {
      await reloadReview(job)
      reviewSending.current = false
    }
  }, [studyId, estimateUsd, addAssistantText, reloadReview])

  const reviewJobId = review?.jobId
  useEffect(() => {
    if (!isAdmin || !studyId || reviewJobId !== studyId || reviewSending.current) return // only an admin may send, so only an admin recovers
    let batchId: string | null = null
    try { batchId = localStorage.getItem(`review-batch:${studyId}`) } catch { return }
    if (!batchId) return
    const job = studyId
    const forget = () => { try { localStorage.removeItem(`review-batch:${job}`) } catch { /* storage is optional */ } }
    reviewSending.current = true
    let finished = false
    void sendBatch(job, batchId, event => {
      if (event.type === 'error') { forget(); throw new Error(event.message) }
      if (event.type === 'done') {
        if (event.batch.status === 'failed') { forget(); throw new Error(event.batch.error || 'The review pass failed') }
        finished = true
        forget()
        addAssistantText(`Recovered the review: ${reviewOutcomeCounts(event.cards)}${droppedNote(event.batch.dropped ?? [])}.`)
      }
    }).catch(err => {
      if ([401, 403, 404].includes((err as { status?: number }).status ?? 0)) forget() // the server will never take this batch
      addAssistantText(`Couldn't reconnect to the review: ${(err as Error).message}`)
    })
      .finally(() => { reviewSending.current = false; void reloadReview(job); if (!finished) addAssistantText('The saved review can be recovered when you reopen this drawing.') })
  }, [isAdmin, studyId, reviewJobId, addAssistantText, reloadReview])

  const handleCardDecision = useCallback(async (id: string, action: 'accept' | 'reject' | 'undo') => {
    if (!studyId) return
    const job = studyId
    try {
      const result = await decideCard(job, id, action)
      clearFocus()
      await paintPipelineDocument(result.effectiveNodes, 'reviewed changes', true)
      const state = await getReview(job)
      setLoadedReview(prev => prev?.jobId === job ? { ...prev, state } : prev)
      refreshWorksheetCounts() // a decision can flag a node's worksheet rows
      if (result.stale.length) addAssistantText(`Changes needing another review: ${result.stale.join(', ')}.`)
      if (!state.cards.some(c => c.status === 'pending' && c.change.type !== 'unresolved')) {
        const accepted = state.cards.filter(c => c.status === 'accepted').length
        const rejected = state.cards.filter(c => c.status === 'rejected').length
        addAssistantText(`Review decisions: ${accepted} accepted, ${rejected} rejected; ${state.openCount} items still open.`)
      }
    } catch (err) { addAssistantText(`Couldn't ${action} the change: ${(err as Error).message}`); throw err } // the card shows it too
  }, [studyId, paintPipelineDocument, addAssistantText, refreshWorksheetCounts])

  // Boxes entities by role (replacing any earlier focus) and zooms to fit them all.
  // Used by an opened question row and by a clicked change card.
  const handleFocusEntities = useCallback(
    (label: string | null, items: FocusItem[], lines: ChangeLine[] = [], fitAll = true, zoom = true, nodePreview?: NodeDrawingPreview) => {
      clearFocus()
      if (label) markZoom(`click: focus ${label}`, true)
      const entities = review?.entities ?? []
      const boxed = label ? items.flatMap(({ id, role }) => { const entity = entities.find((e) => e.id === id); return entity && (entity.pageIndex ?? 0) === 0 && entity.bbox ? [{ entity, role }] : [] }) : []
      const routes = nodePreview?.routes.filter(route => route.pageIndex === 0 && route.points.length > 1) ?? []
      if (label) markZoom(`boxes found: ${boxed.length} of ${items.length}`)
      const page = document.querySelector<HTMLElement>('.pdfViewer .page[data-page-number="1"]')
      const container = page?.parentElement?.parentElement
      if (!label || !page || !container || (!boxed.length && !routes.length)) return
      const overlay = document.createElement('div')
      overlay.dataset.focusOverlay = label
      overlay.style.cssText = 'position:fixed;z-index:10;pointer-events:none;overflow:hidden'
      for (const { entity, role } of boxed) {
        const highlight = document.createElement('div')
        highlight.dataset.focusEntity = entity.id
        highlight.dataset.role = role
        highlight.title = `${label} · ${entity.tag ?? entity.id}`
        highlight.style.cssText = `position:absolute;box-sizing:border-box;border:${role === 'before' ? '4px dashed #ff5a52' : `2px solid ${role === 'after' ? '#3d8bff' : '#06b6d4'}`}`
        overlay.appendChild(highlight)
      }
      const updateRoutes = routes.length ? drawNodeRoutePreview(overlay, routes) : undefined
      const routeIds = new Set(routes.map(route => route.id))
      const baseRouteIds = new Set([...paintedNodes.current.values()].flatMap(annotations => annotations.flatMap(annotation => {
        const node = annotation.extensions?.hazopNode as { entityId?: string } | undefined
        return node?.entityId && routeIds.has(node.entityId) ? [annotation.id] : []
      })))
      const restoreRoutes = baseRouteIds.size ? hideOriginalNodeRoutes(baseRouteIds) : undefined
      const routePoints = routes.flatMap(route => route.points)
      const anchors = boxed.filter(({entity}) => nodePreview?.anchors?.includes(entity.id))
      const anchorPoints = routePoints.length ? routePoints : (anchors.length ? anchors : boxed).map(({entity}) => entity.bbox!)
      // The change label: one line per old (red, struck through) or new (blue) value. textContent only: the text is model output.
      let labelBox: HTMLElement | undefined
      if (nodePreview?.reason) {
        labelBox = document.createElement('div')
        labelBox.dataset.nodeChangeCallout = label
        labelBox.style.cssText = 'position:absolute;pointer-events:auto;max-width:min(360px,95%);background:#fff;color:#182638;border:1px solid #2a78d6;border-radius:6px;padding:6px 8px;box-shadow:0 2px 8px #17243d29;font:12px/1.4 system-ui,sans-serif;overflow-wrap:anywhere'
        labelBox.textContent = nodePreview.reason
        overlay.appendChild(labelBox)
      } else if (lines.length) {
        labelBox = document.createElement('div')
        labelBox.dataset.focusLabel = label
        labelBox.style.cssText = 'position:absolute;pointer-events:auto;max-width:360px;background:#fff;border:1px solid #06b6d4;font:12px system-ui,sans-serif'
        for (const { role, text } of lines) {
          const line = document.createElement('div')
          line.dataset.change = role
          line.textContent = text
          line.title = text
          line.style.cssText = `white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:${role === 'before' ? '#c62828;text-decoration:line-through' : '#1f5fd1'}`
          labelBox.appendChild(line)
        }
        overlay.appendChild(labelBox)
      }
      document.body.appendChild(overlay)
      const updateOverlay = () => {
        const p = page.getBoundingClientRect(), c = container.getBoundingClientRect()
        Object.assign(overlay.style, { left: `${c.left}px`, top: `${c.top}px`, width: `${c.width}px`, height: `${c.height}px` })
        boxed.forEach(({ entity }, i) => {
          const box = entity.bbox!
          const child = overlay.children[i] as HTMLElement
          Object.assign(child.style, { left: `${p.left + page.clientLeft - c.left + box.x * page.clientWidth}px`, top: `${p.top + page.clientTop - c.top + box.y * page.clientHeight}px`, width: `${box.width * page.clientWidth}px`, height: `${box.height * page.clientHeight}px` })
        })
        updateRoutes?.(p.left + page.clientLeft - c.left, p.top + page.clientTop - c.top, page.clientWidth, page.clientHeight,
          pageDims[0]?.width ? page.clientWidth / pageDims[0].width : 1)
        if (labelBox) { // just above the top-left of the boxes' union, or at the top edge when there is no room
          const left = Math.min(...anchorPoints.map(point => point.x)), top = Math.min(...anchorPoints.map(point => point.y))
          const labelLeft = p.left + page.clientLeft - c.left + left * page.clientWidth
          Object.assign(labelBox.style, { left: `${nodePreview?.reason ? Math.max(4, Math.min(labelLeft, c.width - labelBox.offsetWidth - 4)) : labelLeft}px`, top: `${Math.max(0, p.top + page.clientTop - c.top + top * page.clientHeight - labelBox.offsetHeight - 4)}px` })
        }
      }
      const observer = new ResizeObserver(updateOverlay)
      observer.observe(page)
      observer.observe(container)
      container.addEventListener('scroll', updateOverlay, { passive: true })
      window.addEventListener('resize', updateOverlay)
      setFocusOverlayCleanup(() => { observer.disconnect(); container.removeEventListener('scroll', updateOverlay); window.removeEventListener('resize', updateOverlay); restoreRoutes?.(); overlay.remove() })
      updateOverlay()
      if (!zoom) return
      // A question row keeps zooming to its first item; a card fits all of its boxes.
      const boxes = nodePreview && (routes.length || anchors.length)
        ? (routes.length ? routePoints.map(({x, y}) => ({x,y,width:0,height:0})) : anchors.map(({entity}) => entity.bbox!))
        : (fitAll ? boxed : boxed.slice(0, 1)).map(({ entity }) => entity.bbox!)
      const x = Math.min(...boxes.map((b) => b.x)), y = Math.min(...boxes.map((b) => b.y))
      zoomViewerTo({ x, y, width: Math.max(...boxes.map((b) => b.x + b.width)) - x, height: Math.max(...boxes.map((b) => b.y + b.height)) - y }, 0)
    },
    [review, pageDims],
  )
  const handleFocusItem = useCallback(
    (itemId: string | null) => {
      const item = itemId ? review?.state.items.find((i) => i.id === itemId) : undefined
      handleFocusEntities(item ? item.id : null, (item?.entityIds ?? []).map((id) => ({ id, role: 'about' as const })), [], false)
    },
    [review, handleFocusEntities],
  )

  // "Ask about selection": the next rectangle drawn becomes a selection, and is removed.
  const handleAnnotationAdded = useCallback(
    (a: Annotation) => {
      if (!selecting || !review || a.target.geometry.type !== 'rect') return
      if (a.target.pageIndex !== 0) {
        addAssistantText('Selection is available on page 1 only; this drawing page cannot yet be matched safely to entities.')
        syncCanvas(a.id)
        return
      }
      const dims = pageDims[a.target.pageIndex]
      if (!dims) {
        addAssistantText('The page size is not known yet, so the selection could not be read. Try again once the nodes are painted.')
        return
      }
      const g = a.target.geometry.rect
      const rect = { x: g.x / dims.width, y: g.y / dims.height, width: g.width / dims.width, height: g.height / dims.height }
      setSelection({ ids: entitiesInRect(review.entities.filter(e => (e.pageIndex ?? 0) === 0), rect), rect })
      syncCanvas(a.id)
    },
    [selecting, review, pageDims, addAssistantText, syncCanvas, setSelection],
  )

  const handleAddComment = useCallback(
    async (text: string) => {
      if (!studyId || !selection) return
      try {
        await addComment(studyId, text, selection.ids, selection.rect)
      } catch (err) {
        addAssistantText(`Couldn't add the question: ${(err as Error).message}`)
        throw err // the selection prompt shows it too
      }
      setSelecting(false)
      await reloadReview(studyId)
    },
    [studyId, selection, addAssistantText, reloadReview, setSelecting],
  )

  // A run still going when the page was opened (the upload screen's list): its live progress in the same
  // dialog, over the same stream; the finished drawing is then in the list, opened from there.
  const [runsRefresh, setRunsRefresh] = useState(0)
  const handleFollowRun = useCallback((run: ActiveRun) => {
    // Already tracked (followed before, or started in this viewer): just show its dialog again.
    if (runOwner.current?.runId === run.runId) {
      setPipelineRun((r) => r && { ...r, open: true })
      return
    }
    runOwner.current?.abort?.abort()
    const abort = new AbortController()
    const owner = { runId: run.runId as string | null, abort }
    runOwner.current = owner
    const update = (change: (r: PipelineRun) => Partial<PipelineRun>) => {
      if (runOwner.current === owner) setPipelineRun((r) => (r ? { ...r, ...change(r) } : r))
    }
    setPipelineRun({ open: true, phase: 'running', startedAt: Date.parse(run.startedAt ?? run.queuedAt) || Date.now(), events: [], fileName: run.fileName, runId: run.runId, consolidating: run.maxNodes !== null, followed: true, queued: run.state === 'queued' ? run.ahead : undefined })
    let failure: string | undefined = 'We lost track of this run. Check your analysed drawings; it may have finished.'
    void followRun(run.runId, (event) => {
      const runEvent = parseRunEvent(event, Date.now())
      if (runEvent) update((r) => ({ events: [...r.events, runEvent] }))
      if (event.type === 'queued') update(() => ({ queued: event.ahead }))
      else if (event.type === 'started') update(() => ({ queued: undefined }))
      else if (event.type === 'error') failure = event.message
      else if (event.type === 'result') failure = undefined
    }, abort.signal).catch(() => undefined).then(() => {
      if (runOwner.current !== owner) return
      owner.runId = null
      update(() => (failure ? { phase: 'failed', finishedAt: Date.now(), error: failure, queued: undefined } : { phase: 'done', finishedAt: Date.now(), queued: undefined }))
      setRunsRefresh((n) => n + 1)
    })
  }, [])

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

  // Breadcrumb data for the shell's top bar.
  useEffect(() => { onFileName?.(pdfData ? fileName : '') }, [onFileName, pdfData, fileName])
  // The toolbar's width class comes from the stage's own width (a media query would see the viewport, not the room left by the chat).
  useEffect(() => {
    const el = drawingStage.current
    if (!SHELL_V6 || !el) return
    const ro = new ResizeObserver(([entry]) => setStageClass(stageClassFor(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [pdfData])
  useEffect(() => {
    const el = drawingStage.current
    return ENGINE_A11Y_PATCH && el ? patchEngineButtonNames(el) : undefined
  }, [pdfData])
  const drawerShown = !isWide && !chatIsCollapsed
  const reportViewer = tour?.reportViewer
  const traceRunning = messages.some((message) => message.kind === 'reasoning' && message.status === 'running')
  const tourRunning = isBusy || traceRunning || pipelineRun?.phase === 'running' || runPlant3d?.status === 'running'
  const tourBlocked = tourRunning || !!(pipelineRun?.open || harnessCard?.open || worksheetNode || manualItem)
  const tourReviewTab = sidebarTab ?? (review && (review.state.items.length || review.state.cards.length) ? 'questions' : 'chat')
  const hideTourGem = !chatIsCollapsed && tourStep !== 'worksheet-entry' && tourStep !== 'zoom-point' && tourReviewTab !== 'chat'
  const tourDrawing = !!pdfData
  const tourAnalysed = reviewedNodes.length > 0
  const tourReady = annotatorReady && !opening && !checkingRun && !loadingTrace
  const tourZoom = useMemo(() => messages.some((m) => m.kind === 'reasoning' && !m.cardOnly && m.items.some((item) => item.type === 'zoom')), [messages])
  useEffect(() => {
    reportViewer?.({ drawing: tourDrawing, analysed: tourAnalysed, ready: tourReady, running: tourRunning, blocked: tourBlocked, zoom: tourZoom, hideGem: hideTourGem })
  }, [reportViewer, tourDrawing, tourAnalysed, tourReady, tourRunning, tourBlocked, tourZoom, hideTourGem])
  useEffect(() => {
    return () => reportViewer?.(null)
  }, [reportViewer])
  // Closing the drawer (Esc, scrim, collapse) hands focus back to the edge tab.
  const drawerWasShown = useRef(false)
  useEffect(() => {
    if (!tourStep && drawerWasShown.current && !drawerShown) document.querySelector<HTMLElement>('.chat-edge-tab')?.focus()
    drawerWasShown.current = drawerShown
  }, [drawerShown, tourStep])
  useEffect(() => {
    if (!drawerShown) return
    // Esc belongs to whatever is open on top (a dialog or menu); only then does the drawer close.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented || document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"]')) return
      e.preventDefault()
      setDrawerOpen(false)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [drawerShown])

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
          onFollowRun={handleFollowRun}
          refreshKey={runsRefresh}
          onManageBots={BOTS_ENABLED ? () => setBotsOpen(true) : undefined}
        />
        {BOTS_ENABLED && botsOpen && <BotsPanel studyId={null} rightOffset={0} onClose={() => setBotsOpen(false)} onNodesChanged={() => {}} />}
        {pipelineRun?.open && <PipelineRunDialog run={pipelineRun} onClose={() => setPipelineRun((run) => run && { ...run, open: false })} />}
      </>
    )

  const harnessMsg = harnessCard ? messages.find((m): m is Extract<ChatMessage, { kind: 'reasoning' }> => m.id === harnessCard.id && m.kind === 'reasoning') : undefined
  const harnessView: HarnessView | undefined = harnessMsg && { items: harnessMsg.items, status: harnessMsg.status, thinking: harnessMsg.thinking, error: harnessMsg.error, ...(harnessMsg.status !== 'running' && { elapsedS: harnessMsg.elapsedS, costUsd: harnessMsg.costUsd }) }

  const nodeFilter: NodeFilter | null = reviewNode
    ? { label: nodeName(reviewNode), matches: (ids: string[]) => ids.some((id) => id === reviewNode.nodeId || id === reviewNode.nodeUuid), onClear: () => setReviewNode(null) }
    : null
  return (
    <>
      {/* onMouseDownCapture, not onClick: it needs to fire before InkLayer's
          own stage handlers so the coordinates are ready by the time
          onAnnotationSelected fires in the same interaction. */}
      <div className="viewer-shell" data-chat-docked={dockW ? '' : undefined}>
      <div ref={drawingStage} className="ds-stage" data-tour="drawing-dock" data-w={stageClass} onPointerDownCapture={(e) => (lastClickPos.current = { x: e.clientX, y: e.clientY })}>
        <div ref={drawHost} className="ds-stage-draw" data-tour="drawing">
        <PdfAnnotator
          // Bumped whenever a node is proposed/accepted/rejected/undone:
          // PdfAnnotator only reads initialAnnotations at mount, so any change
          // means remounting (see canvasAnnotations/syncCanvas above).
          key={annotatorKey}
          title={fileName}
          data={viewerData!}
          locale="en-US"
          appearance="light"
          initialScale={drawingScale}
          user={REVIEWER}
          initialAnnotations={canvasAnnotations}
          // PdfAnnotator computes its internal page-fit scale from this size
          // directly, so it needs a real viewport-based size rather than a
          // percentage of a flex parent (percentages here produced a bad
          // initial scale). The chat panel is fixed-position and overlays on
          // top, so this just needs to leave room for it on the right.
          layoutStyle={SHELL_V6 ? ({ width: '100%', height: '100%' } as const) : {
            width: embedded
              ? chatIsCollapsed
                ? 'calc(100vw - var(--viewer-sidebar-width, 0px))'
                : `calc(100vw - var(--viewer-sidebar-width, 0px) - ${CHAT_WIDTH_PX}px)`
              : chatIsCollapsed ? '100vw' : `calc(100vw - ${CHAT_WIDTH_PX}px)`,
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
            annotatorApiRef.current = { getAnnotations: props.getAnnotations, exportToPdf: props.exportToPdf }
            return (
              <ViewerToolbar
                {...props}
                onRunPipeline={runWorkflow}
                onRunHarness={handleRunHarness}
                onOpenPackage={() => setPackageOpen(true)}
                onOpenBots={() => setBotsOpen(true)}
                onOpenRecommendations={() => setRecsOpen(true)}
                hasStudy={!!studyId}
                onOpen3d={() => {
                  // The run's own 3D build is going: show it on the run card, not in a second window.
                  if (pipelineRun && runPlant3d?.status === 'running') { setCardOn3d(true); setPipelineRun((run) => run && { ...run, open: true }) } else setPlant3dOpen(true)
                }}
                onOpenNodes3d={() => setNodes3dOpen(true)}
                onExportFailed={setExportError}
                is3dBusy={plant3dBusy || runPlant3d?.status === 'running'}
                packageProgress={studyPackage && { provided: studyPackage.checklist.provided, total: studyPackage.checklist.total }}
                isAnalyzing={isBusy}
                is3dProcessing={!isBusy && !!pipelineRun && runPlant3d?.status === 'running'}
                onShowProgress={pipelineRun ? () => setPipelineRun((run) => run && { ...run, open: true }) : harnessCard ? () => setHarnessCard((c) => c && { ...c, open: true }) : undefined}
                nodes={chatNodes}
                onJumpToNode={jumpToNode}
                onOpenChat={chatIsCollapsed ? () => (isWide ? setChatCollapsed(false) : setDrawerOpen(true)) : undefined}
                is3dOpen={plant3dOpen || nodes3dOpen}
                on2d={() => { setPlant3dOpen(false); setNodes3dOpen(false) }}
                // Viewer width minus the search/comment icons on the header's left.
                maxWidth={SHELL_V6 ? undefined : `calc(${chatIsCollapsed ? '100vw' : `100vw - ${CHAT_WIDTH_PX}px`} - var(--viewer-sidebar-width, 0px) - ${TOOLBAR_LEADING_PX}px)`}
              />
            )
          }}
          // These callbacks are the seam this app will hand to the review agent
          // later: every create/update/delete/select event, plus the final saved
          // set, is already surfaced here.
          onLoad={handleDrawingLoaded}
          onSave={(annotations) => console.log('[pid-viewer] saved', annotations)}
          onAnnotationAdded={(a) => {
            console.log('[pid-viewer] annotation added', a)
            handleAnnotationAdded(a)
          }}
          onAnnotationUpdated={(a) => console.log('[pid-viewer] annotation updated', a)}
          onAnnotationDeleted={(id) => console.log('[pid-viewer] annotation deleted', id)}
          onAnnotationSelected={handleAnnotationClicked}
        />
        <StageOverlay hideGuide={!!tourStep} host={drawHost} ready={annotatorReady ? annotatorKey : -1} nodes={reviewedNodes} />
        </div>
        <DrawingDock nodes={reviewedNodes} onShowNode={showNode} marksOn={nodesVisible} marksDisabled={!annotatorReady} onToggleMarks={toggleDrawingNodes} />
      </div>
      </div>
      {pipelineRun?.open && (
        <PipelineRunDialog plant3d={runPlant3d ?? undefined} startIn3d={cardOn3d} run={{ ...pipelineRun, preview: runThumb?.data === pdfData ? runThumb?.url : undefined }} onClose={() => { setCardOn3d(false); setPipelineRun((run) => run && { ...run, open: false }) }} />
      )}
      {harnessCard?.open && harnessMsg && (
        <PipelineRunDialog mode="harness" harness={harnessView} onStop={isAdmin && harnessMsg.runId ? () => stopRun(harnessMsg.runId) : undefined} onClose={() => setHarnessCard((c) => c && { ...c, open: false })}
          run={{ open: true, phase: 'running', startedAt: harnessCard.startedAt, finishedAt: harnessCard.finishedAt, events: [], consolidating: false, fileName: harnessCard.fileName, runId: harnessMsg.runId || undefined }} />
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
          onShowReview={review ? () => { setReviewNode(getNodeByKey(mergeMenu.key) ?? null); setMergeMenu(null) } : undefined}
          onClose={() => setMergeMenu(null)}
        />
      )}
      <ReviewSidebar
        jobId={review?.jobId ?? null}
        review={review?.state ?? null}
        entities={review?.entities ?? []}
        tab={tourStep === 'worksheet-entry' || tourStep === 'zoom-point' ? 'chat' : sidebarTab}
        onTabChange={setSidebarTab}
        collapsed={chatIsCollapsed}
        onToggleCollapsed={() => (isWide ? setChatCollapsed((c) => !c) : setDrawerOpen((o) => !o))}
        messages={messages}
        isSending={isBusy}
        status={checkingRun ? 'Checking whether this file already has a run…' : opening ? 'Opening this drawing…' : loadingTrace ? 'Loading…' : null}
        reviewLoading={reviewLoading}
        onSendMessage={handleSend}
        onStopRun={stopRun}
        onZoomPoint={handleZoomPoint}
        onShowNode={showNode}
        onNodeStatusChange={handleNodeStatusChange}
        onOpenWorksheet={openWorksheet}
        worksheetCounts={worksheetCounts}
        worksheetFlagged={worksheetFlagged}
        selecting={selecting}
        onToggleSelecting={() => setSelecting(!selecting)}
        selection={selection}
        onAnswer={handleAnswer}
        onReuse={handleReuse}
        onSendAnswers={handleReviewSend}
        onFocusItem={handleFocusItem}
        onEditByHand={setManualItem}
        onAddComment={handleAddComment}
        onCancelSelection={() => setSelecting(false)}
        manualItem={manualItem}
        onCloseManual={() => { setManualItem(null); if (review) void reloadReview(review.jobId) }}
        onDecide={handleCardDecision}
        onFocus={handleFocusEntities}
        nodeFilter={nodeFilter}
      />
      {drawerShown && <div className="chat-scrim" {...backdropClose(() => setDrawerOpen(false))} />}
      {recsOpen && studyId && (
        <RecommendationsModal
          studyId={studyId}
          nodes={reviewedNodes}
          rightOffset={dockW}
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
          rightOffset={dockW}
          onClose={() => {
            setWorksheetNode(null)
            setWorksheetFocus(null)
            flashNode(worksheetNode)
          }}
          allNodes={reviewedNodes}
          focus={worksheetFocus}
          onRowsChanged={handleWorksheetRowsChanged}
          onDeleteCommitted={() => {
            if (studyId && studyIdRef.current === studyId) refreshWorksheetCounts()
          }}
          onDeleteFailed={(message) => {
            if (studyId && studyIdRef.current === studyId) setWorksheetDeleteError(message)
          }}
          escapeEnabled={active && !drawerShown && !packageOpen && !botsOpen && !plant3dOpen && !nodes3dOpen && !recsOpen && !pipelineRun?.open && !harnessCard?.open}
          refreshKey={worksheetVersion}
          generate={worksheetGeneration.stateOf(worksheetNodeId(worksheetNode))}
          onGenerate={() => void worksheetGeneration.start(worksheetNodeId(worksheetNode), worksheetNode.nodeUuid)}
          onClearGenerate={() => worksheetGeneration.clear(worksheetNodeId(worksheetNode))}
          packageMissing={studyPackage ? studyPackage.checklist.missing : null}
          onOpenPackage={() => setPackageOpen(true)}
          readOnly={!canEditWorksheet}
          onSendToAgent={(message, display) => void handleSend(message, display)}
          agentBusy={isBusy}
        />
      )}
      {exportError && (
        <div className="ds-toast" role="alert">
          <span>Could not export the PDF: {exportError}</span>
          <button type="button" className="ds-btn" onClick={() => setExportError(null)}>Dismiss</button>
        </div>
      )}
      {worksheetDeleteError && (
        <div className="ds-toast" role="alert">
          <span>Could not delete worksheet row: {worksheetDeleteError}</span>
          <button type="button" className="ds-btn" onClick={() => setWorksheetDeleteError(null)}>Dismiss</button>
        </div>
      )}
      <Plant3DView
        // One per drawing: a new file starts over (and aborts a generation in flight).
        key={studyId ?? 'pending'}
        pdf={pdfData}
        fileName={fileName}
        open={plant3dOpen && !!studyId}
        studyId={studyId}
        rightOffset={dockW}
        onClose={closePlant3d}
        onBusyChange={setPlant3dBusy}
      />
      {nodes3dOpen && (
        <Suspense fallback={<div className="ds-corner-loading"><Spinner label="Loading the 3D view…" size="md" /></div>}>
          <PlantNodes3D
            key={studyId ?? 'pending'}
            jobId={studyId}
            fileName={fileName}
            nodes={allNodes}
            rightOffset={dockW}
            onClose={closeNodes3d}
          />
        </Suspense>
      )}
      {packageOpen && (
        <StudyPackage
          studyId={studyId}
          fileName={fileName}
          rightOffset={dockW}
          onClose={() => setPackageOpen(false)}
          onChanged={setStudyPackage}
        />
      )}
      {BOTS_ENABLED && botsOpen && (
        <BotsPanel
          studyId={studyId}
          rightOffset={dockW}
          onClose={() => setBotsOpen(false)}
          onNodesChanged={handleBotNodesChanged}
        />
      )}
      {changedFileToast && (
        <ActionToast
          key={changedFileToast}
          title="Same name, file has changed"
          text={`${changedFileToast} matches a saved job, but the drawing content is different.`}
          actionLabel="Start a new run"
          doneTitle="Done"
          doneLabel="New run started"
          onAction={() => {
            if (!isAdmin || isBusy || !pdfData) return false // the run action would do nothing
            void onRun()
            return true
          }}
          onClose={() => setChangedFileToast(null)}
        />
      )}
    </>
  )
}
