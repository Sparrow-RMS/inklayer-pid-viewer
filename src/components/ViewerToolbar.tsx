import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { exportFlatPdf } from '../lib/exportFlatPdf'
import { BOTS_ENABLED } from '../lib/features'
import { pickNodeColor } from '../lib/annotationFromNode'
import { Button, Icon, SplitButton } from '../design'
import { DENIED, useRole } from '../lib/role'
import { INFO, tip } from '../design/tooltipCopy'
import { InfoPopover } from '../design/Tooltip'
import Popover from './Popover'
import Spinner from '../design/Spinner'
import './ViewerToolbar.css'

const Label = ({ children }: { children: string }) => <span className="viewer-toolbar-label">{children}</span>

export default function ViewerToolbar(props: {
  exportToPdf: (fileName?: string) => Promise<void>
  onExportFailed: (message: string) => void
  onRunPipeline: () => void
  /** The paid harness run (Run options menu, admins only). */
  onRunHarness: () => void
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
  /** The Workflow is done but its 3D model is still being built: the header button reopens the run card on it. */
  is3dProcessing?: boolean
  /** Set while a run's progress dialog exists: the busy Run button reopens it. */
  onShowProgress?: () => void
  maxWidth?: string
  /** The nodes in the chat, for the jump-to-node list. */
  nodes: { nodeNumber: number; label: string; colorIndex: number }[]
  onJumpToNode: (nodeNumber: number) => void
  /** Set while the chat is closed or collapsed: shows the Chat button that opens it. */
  onOpenChat?: () => void
  /** A 3D window is open: the 2D | 3D control shows 3D. */
  is3dOpen: boolean
  /** The "2D" side of the control: close the 3D windows and show the drawing. */
  on2d: () => void
}) {
  const { isAdmin } = useRole()
  const [exporting, setExporting] = useState(false) // Export PDF is running: the icon becomes a spinner, same 16px, so the dock does not move
  const [menu, setMenu] = useState<'3d' | 'jump' | 'run' | null>(null)
  const [more3d, setMore3d] = useState(false)
  const trigger = useRef<HTMLElement | null>(null) // the button that opened the menu: Esc gives focus back to it
  const [menuPos, setMenuPos] = useState<{ top: number; left: number; width: number }>({ top: 0, left: 0, width: 280 })
  const toggle = (which: NonNullable<typeof menu>, e: React.MouseEvent<HTMLElement>) => {
    trigger.current = e.currentTarget
    const r = e.currentTarget.getBoundingClientRect()
    // The stage clips its children, so menus stay inside it: left-hand buttons open rightwards, right-hand ones leftwards.
    const bounds = e.currentTarget.closest('.ds-stage')?.getBoundingClientRect() ?? new DOMRect(0, 0, window.innerWidth, window.innerHeight)
    const width = Math.min(which === 'jump' ? 400 : 280, bounds.width - 16)
    const left = which === 'jump' ? r.left : r.right - width
    setMenuPos({ top: r.bottom + 4, left: Math.max(bounds.left + 8, Math.min(left, bounds.right - width - 8)), width })
    setMenu((m) => (m === which ? null : which))
  }
  useEffect(() => {
    if (!menu) return
    // A press inside any dock menu is that menu's own business (its button toggles it).
    const close = (e: PointerEvent | KeyboardEvent) => {
      if (e.defaultPrevented) return // an open info popover took this Esc
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !(e.target as Element).closest('.viewer-toolbar-menu, .viewer-toolbar-menu-list')) {
        if (e instanceof KeyboardEvent) trigger.current?.focus()
        setMenu(null)
      }
    }
    const shut = () => setMenu(null) // the menu is placed from the button's rectangle at open time
    document.addEventListener('pointerdown', close)
    document.addEventListener('keydown', close)
    window.addEventListener('resize', shut)
    return () => {
      document.removeEventListener('pointerdown', close)
      document.removeEventListener('keydown', close)
      window.removeEventListener('resize', shut)
    }
  }, [menu])
  const missing = !!props.packageProgress && props.packageProgress.provided < props.packageProgress.total
  const packageCount = props.packageProgress ? `${props.packageProgress.provided}/${props.packageProgress.total}` : undefined
  const exportNow = () => {
    setExporting(true)
    exportFlatPdf(props.exportToPdf, props.onExportFailed).catch((err: unknown) => props.onExportFailed(err instanceof Error ? err.message : String(err))).finally(() => setExporting(false))
  }
  return (
    // Never scrolls: ViewerToolbar.css drops labels to icons when narrow. The menus are position: fixed so nothing clips them.
    // Order, left to right: Nodes menu, then v5's action row (Chat when the chat is closed, Recommendations, Study package, Bots, Export, 2D | 3D, Run).
    <div className="viewer-toolbar" data-tour="toolbar" style={{ maxWidth: props.maxWidth }}>
      {props.nodes.length > 0 && (
        <div className="viewer-toolbar-menu">
          <Button icon="list" className="tb-nodes" count={props.nodes.length} aria-label="Jump to node in chat" tip={tip('toolbar.nodes')} aria-haspopup="menu" aria-expanded={menu === 'jump'} onClick={(e) => toggle('jump', e)}>
            <Label>Nodes</Label>
            <Icon name="chev-d" className="tb-nodes-caret" />
          </Button>
          {menu === 'jump' && createPortal(
            <div className="viewer-toolbar-menu-list viewer-toolbar-nodes" role="menu" style={menuPos}>
              <div className="viewer-toolbar-head">
                <b>Nodes</b>
                <InfoPopover label="About nodes" title={INFO.nodes[0]}>{INFO.nodes[1]}</InfoPopover>
              </div>
              <div className="viewer-toolbar-nodes-scroll">
                {props.nodes.map((n) => (
                  <button key={n.nodeNumber} role="menuitem" onClick={() => { setMenu(null); props.onJumpToNode(n.nodeNumber) }}>
                    <span className="viewer-toolbar-chip" style={{ '--chip': pickNodeColor(n.colorIndex) } as React.CSSProperties}>N{n.nodeNumber}</span>
                    <span className="viewer-toolbar-node-name">{n.label.replace(/^N\d+\s+/, '')}</span>
                  </button>
                ))}
              </div>
            </div>
          , document.body)}
        </div>
      )}
      <span className="viewer-toolbar-spacer" />
      {/* Every recommendation of the drawing, with its node and cause. */}
      <Button icon="bulb" className="tb-hide-s" aria-label="Recommendations" tip={tip('toolbar.recommendations')} disabled={!props.hasStudy} onClick={props.onOpenRecommendations}><Label>Recommendations</Label></Button>
      {/* The documents a HAZOP team asks for before it starts, and how many are in. */}
      <Button icon="folder" className="tb-hide-s" aria-label="Study package" tip={tip('toolbar.studyPackage')} count={packageCount} countTone={missing ? 'amber' : undefined} onClick={props.onOpenPackage}><Label>Study package</Label></Button>
      {/* The HAZOP team's members: built-in Bots, your own agents, and what each may use (agent/src/hazop_agent/bots/). Parked: lib/features.ts. */}
      {BOTS_ENABLED && <Button icon="bot" className="tb-hide-s" aria-label="Bots" tip={tip('toolbar.bots')} onClick={props.onOpenBots}><Label>Bots</Label></Button>}
      <Button
        className="tb-hide-s"
        aria-label={exporting ? 'Exporting PDF' : 'Export PDF'}
        aria-busy={exporting}
        tip={exporting ? 'Exporting PDF…' : tip('toolbar.exportPdf')}
        disabled={exporting}
        onClick={exportNow}
      >
        {exporting ? <Spinner label="Exporting PDF" size="md" showLabel={false} /> : <Icon name="download" />}
        <Label>Export PDF</Label>
      </Button>
      {/* 2D | 3D: 2D is the drawing; 3D opens the menu of the two 3D views (the plant model, and the nodes in 3D). */}
      <div className="viewer-toolbar-menu tb-hide-s">
        <div className="tb-seg" role="group" aria-label="View">
          <button type="button" aria-pressed={!props.is3dOpen} data-tip="2D drawing||The flat P&ID sheet." onClick={props.on2d}>2D</button>
          <button type="button" aria-label="3D" aria-pressed={props.is3dOpen} aria-haspopup="menu" aria-expanded={menu === '3d'} data-tip={tip('toolbar.view3d')} onClick={(e) => toggle('3d', e)}><Icon name="cube" />3D</button>
        </div>
        {menu === '3d' && createPortal(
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
        , document.body)}
      </div>
      {/* Runs the step1→2→3 LangGraph agent (agent/, `uv run hazop-agent serve`) on the open PDF and paints its nodes when it finishes. */}
      {(props.isAnalyzing || props.is3dProcessing) && props.onShowProgress ? (
        <Button variant="pri" aria-label={props.isAnalyzing ? 'Running, view progress' : '3D processing, view progress'} tip={tip(props.isAnalyzing ? 'toolbar.progress' : 'toolbar.progress3d')} onClick={props.onShowProgress}>
          {props.isAnalyzing ? 'Running…' : <><Spinner label="3D processing" size="md" showLabel={false} />3D processing</>}<Label>view progress</Label>
        </Button>
      ) : (
        <div className="viewer-toolbar-menu viewer-toolbar-split" data-tour="run-menu">
          <SplitButton
            variant="pri"
            icon="play"
            aria-label="Run HAZOP pipeline"
            aria-busy={props.isAnalyzing}
            tip={isAdmin ? tip('toolbar.run') : DENIED}
            disabled={props.isAnalyzing || !isAdmin}
            onClick={props.onRunPipeline}
            menuLabel="Run options"
            onMenu={() => {}}
            menuProps={{ 'aria-expanded': menu === 'run', ...({ 'data-tip': tip('toolbar.runOptions') } as object), hidden: props.isAnalyzing, onClick: (e) => toggle('run', e) }}
          >
            {props.isAnalyzing ? 'Running…' : <span className="viewer-toolbar-label tb-run-label">Run HAZOP pipeline</span>}
          </SplitButton>
          {menu === 'run' && createPortal(
            <div className="viewer-toolbar-menu-list" role="menu" style={menuPos}>
              <button role="menuitem" disabled={!isAdmin} data-tip={isAdmin ? undefined : DENIED} onClick={() => { setMenu(null); props.onRunPipeline() }}>
                <span>Workflow<small>The normal pipeline run</small></span>
              </button>
              <button role="menuitem" disabled={!isAdmin} data-tip={isAdmin ? undefined : DENIED} onClick={() => { setMenu(null); props.onRunHarness() }}>
                <span>Harness run<small>Agents read the drawing step by step and ask questions.</small></span>
              </button>
            </div>
          , document.body)}
        </div>
      )}
      {/* Under 520px everything after Nodes lives here (the shared Popover, so Esc and outside taps work as elsewhere). */}
      <div className="tb-more">
        <Popover label="More" fixed className="tb-more-menu" trigger={({ open, toggle: flip, ref }) => (
          <button ref={ref} type="button" aria-label="More" data-tour="toolbar-more" className="sp-btn tb-more-btn" aria-haspopup="menu" aria-expanded={open} data-tip={tip('toolbar.more')} onClick={flip}>
            <Icon name="more" />
          </button>
        )}>
          <div className="tbm-label">Review</div>
          <button role="menuitem" disabled={!props.hasStudy} onClick={props.onOpenRecommendations}><Icon name="bulb" /><span>Recommendations<small>Suggested safeguards for each node</small></span></button>
          <button role="menuitem" onClick={props.onOpenPackage}><Icon name="folder" /><span>Study package<small>Documents the study needs</small></span>{packageCount && <span className={`viewer-toolbar-pill${missing ? ' warn' : ''}`}>{packageCount}</span>}</button>
          {BOTS_ENABLED && <button role="menuitem" onClick={props.onOpenBots}><Icon name="bot" /><span>Bots<small>Your HAZOP team's assistants</small></span></button>}
          <div className="tbm-label">View</div>
          <button role="menuitem" aria-pressed={!props.is3dOpen} onClick={props.on2d}><Icon name="rect" /><span>2D drawing<small>The flat P&amp;ID sheet</small></span></button>
          <button role="menuitem" data-keep-open aria-haspopup="menu" aria-expanded={more3d} onClick={() => setMore3d((v) => !v)}><Icon name="cube" /><span>3D<small>Plant model and nodes in 3D</small></span><Icon name="chev-r" className="tbm-chev" /></button>
          <div className="tbm-sub" data-open={more3d} {...(more3d ? {} : { inert: true })}>
            <div>
              <button role="menuitem" onClick={props.onOpen3d}><Icon name="layers" /><span>{props.is3dBusy ? '3D view (building…)' : '3D view'}<small>Whole drawing as a plant model</small></span></button>
              <button role="menuitem" onClick={props.onOpenNodes3d}><Icon name="tree" /><span>Nodes in 3D<small>HAZOP nodes from the pipeline results</small></span></button>
            </div>
          </div>
          <div className="tbm-label">Export</div>
          <button role="menuitem" disabled={exporting} onClick={exportNow}>{exporting ? <Spinner label="Exporting PDF" size="md" showLabel={false} /> : <Icon name="download" />}<span>Export PDF<small>Drawing with node boxes and arrows</small></span></button>
        </Popover>
      </div>
    </div>
  )
}
