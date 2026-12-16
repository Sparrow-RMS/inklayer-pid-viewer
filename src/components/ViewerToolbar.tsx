import { useEffect, useRef, useState } from 'react'
import { exportFlatPdf } from '../lib/exportFlatPdf'
import { BOTS_ENABLED } from '../lib/features'
import { pickNodeColor } from '../lib/annotationFromNode'
import { DENIED, useRole } from '../lib/role'
import { INFO, tip } from '../design/tooltipCopy'
import { InfoPopover } from '../design/Tooltip'
import Popover from './Popover'
import Spinner from '../design/Spinner'
import './ViewerToolbar.css'

const ICON = { viewBox: '0 0 16 16', 'aria-hidden': true } as const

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
  /** Set while a run's progress dialog exists: the busy Run button reopens it. */
  onShowProgress?: () => void
  maxWidth?: string
  /** The nodes in the chat, for the jump-to-node list. */
  nodes: { nodeNumber: number; label: string; colorIndex: number }[]
  onJumpToNode: (nodeNumber: number) => void
}) {
  const { isAdmin } = useRole()
  const [exporting, setExporting] = useState(false) // Export PDF is running: the icon becomes a spinner, same 16px, so the dock does not move
  const [menu, setMenu] = useState<'3d' | 'jump' | 'run' | 'review' | null>(null)
  const trigger = useRef<HTMLElement | null>(null) // the button that opened the menu: Esc gives focus back to it
  const [menuPos, setMenuPos] = useState<{ top: number; left: number; width: number }>({ top: 0, left: 0, width: 280 })
  const toggle = (which: NonNullable<typeof menu>, e: React.MouseEvent<HTMLElement>) => {
    trigger.current = e.currentTarget
    const r = e.currentTarget.getBoundingClientRect()
    // The stage clips its children, so menus stay inside it: left-hand buttons open rightwards, right-hand ones leftwards.
    const bounds = e.currentTarget.closest('.ds-stage')?.getBoundingClientRect() ?? new DOMRect(0, 0, window.innerWidth, window.innerHeight)
    const width = Math.min(which === 'jump' ? 400 : 280, bounds.width - 16)
    const left = which === 'run' || which === 'jump' ? r.left : r.right - width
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
  const missing = props.packageProgress && props.packageProgress.provided < props.packageProgress.total
  const packageBadge = props.packageProgress && <span className={`viewer-toolbar-pill${missing ? ' warn' : ''}`}>{props.packageProgress.provided}/{props.packageProgress.total}</span>
  const exportNow = () => {
    setExporting(true)
    exportFlatPdf(props.exportToPdf, props.onExportFailed).catch((err: unknown) => props.onExportFailed(err instanceof Error ? err.message : String(err))).finally(() => setExporting(false))
  }
  return (
    // Never scrolls: ViewerToolbar.css drops labels to icons when narrow. The 3D menu is position: fixed so nothing clips it.
    <div className="viewer-toolbar" style={{ maxWidth: props.maxWidth }}>
      {/* Runs the step1→2→3 LangGraph agent (agent/, `uv run hazop-agent
          serve`) on the open PDF and paints its nodes when it finishes. */}
      {props.isAnalyzing && props.onShowProgress ? (
        <button className="primary" aria-label="Running, view progress" onClick={props.onShowProgress} data-tip={tip('toolbar.progress')}>
          Running…<span className="viewer-toolbar-label"> view progress</span>
        </button>
      ) : (
        <div className="viewer-toolbar-menu viewer-toolbar-split">
          <button className="primary" aria-label="Run HAZOP pipeline" aria-busy={props.isAnalyzing} onClick={props.onRunPipeline} disabled={props.isAnalyzing || !isAdmin} data-tip={isAdmin ? tip('toolbar.run') : DENIED}>
            <svg {...ICON}><path d="M4.5 3v10l8-5z" /></svg>
            {props.isAnalyzing ? 'Running…' : <span className="viewer-toolbar-label tb-run-label">Run HAZOP pipeline</span>}
          </button>
          {!props.isAnalyzing && (
            <button className="primary icon" aria-label="Run options" aria-haspopup="menu" aria-expanded={menu === 'run'} data-tip={tip('toolbar.runOptions')} onClick={(e) => toggle('run', e)}>
              <svg {...ICON}><path d="M4 6l4 4 4-4" /></svg>
            </button>
          )}
          {menu === 'run' && (
            <div className="viewer-toolbar-menu-list" role="menu" style={menuPos}>
              <button role="menuitem" disabled={!isAdmin} data-tip={isAdmin ? undefined : DENIED} onClick={() => { setMenu(null); props.onRunPipeline() }}>
                <span>Workflow<small>The normal pipeline run</small></span>
              </button>
              <button role="menuitem" disabled={!isAdmin} data-tip={isAdmin ? undefined : DENIED} onClick={() => { setMenu(null); props.onRunHarness() }}>
                <span>Harness run (paid)<small>Agents read the drawing and ask questions. Costs money.</small></span>
              </button>
            </div>
          )}
        </div>
      )}
      {props.nodes.length > 0 && (
        <div className="viewer-toolbar-menu">
          <button aria-label="Jump to node in chat" data-tip={tip('toolbar.nodes')} aria-haspopup="menu" aria-expanded={menu === 'jump'} onClick={(e) => toggle('jump', e)}>
            <svg {...ICON}><path d="M3 4h10M3 8h10M3 12h6" /></svg>
            <span className="viewer-toolbar-label">Nodes</span>
            <span className="viewer-toolbar-pill viewer-toolbar-count">{props.nodes.length}</span>
            <svg className="tb-nodes-caret" {...ICON}><path d="M4 6l4 4 4-4" /></svg>
          </button>
          {menu === 'jump' && (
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
          )}
        </div>
      )}
      <span className="viewer-toolbar-spacer" />
      {/* Review tools: what a HAZOP team looks at around the nodes. Hidden under 520px (they live in More). */}
      <div className="viewer-toolbar-menu tb-hide-s">
        <button aria-label="Review tools" data-tip={tip('toolbar.review')} aria-haspopup="menu" aria-expanded={menu === 'review'} onClick={(e) => toggle('review', e)}>
          <svg {...ICON}><path d="M3 3.5h10v7H8l-3 3v-3H3zM6 6.5h4" /></svg>
          <span className="viewer-toolbar-label">Review</span>
          <svg {...ICON}><path d="M4 6l4 4 4-4" /></svg>
        </button>
        {menu === 'review' && (
          <div className="viewer-toolbar-menu-list" role="menu" style={menuPos}>
            {/* Every recommendation of the drawing, with its node and cause. */}
            <button role="menuitem" aria-label="Recommendations" disabled={!props.hasStudy} onClick={() => { setMenu(null); props.onOpenRecommendations() }}>
              <span>Recommendations<small>Actions the analysis suggests</small></span>
            </button>
            {/* The documents a HAZOP team asks for before it starts, and how many are in. */}
            <div className="viewer-toolbar-row">
              <button role="menuitem" aria-label="Study package" onClick={() => { setMenu(null); props.onOpenPackage() }}>
                <span>Study package<small>Documents the study needs</small></span>
                {packageBadge}
              </button>
              <InfoPopover label="About the study package" title={INFO.studyPackage[0]}>{INFO.studyPackage[1]}</InfoPopover>
            </div>
            {/* The HAZOP team's members: built-in Bots, your own agents, and what each may use (agent/src/hazop_agent/bots/). Parked: lib/features.ts. */}
            {BOTS_ENABLED && (
              <button role="menuitem" aria-label="Bots" onClick={() => { setMenu(null); props.onOpenBots() }}>
                <span>Bots<small>The assistants on this study</small></span>
              </button>
            )}
          </div>
        )}
      </div>
      <div className="viewer-toolbar-menu tb-hide-s">
        <button aria-label="3D" data-tip={tip('toolbar.view3d')} aria-haspopup="menu" aria-expanded={menu === '3d'} onClick={(e) => toggle('3d', e)}>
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
      <button
        className="icon tb-hide-s"
        aria-label={exporting ? 'Exporting PDF' : 'Export PDF'}
        aria-busy={exporting}
        data-tip={exporting ? 'Exporting PDF…' : tip('toolbar.exportPdf')}
        disabled={exporting}
        onClick={exportNow}
      >
        {exporting ? <Spinner label="Exporting PDF" size="md" showLabel={false} /> : <svg {...ICON}><path d="M4 1.5h5.5L12.5 4.5v10h-8.5zM9.5 1.5v3h3M8 7v4M6.2 9.3L8 11l1.8-1.7" /></svg>}
        <span className="viewer-toolbar-label">Export PDF</span>
      </button>
      {/* Under 520px everything after Nodes lives here (the shared Popover, so Esc and outside taps work as elsewhere). */}
      <div className="tb-more">
        <Popover label="More" fixed trigger={({ open, toggle: flip, ref }) => (
          <button ref={ref} aria-label="More" className="icon" aria-haspopup="menu" aria-expanded={open} data-tip={tip('toolbar.more')} onClick={flip}>
            <svg {...ICON}><path d="M3.5 8h.01M8 8h.01M12.5 8h.01" strokeWidth="2.5" /></svg>
          </button>
        )}>
          <button role="menuitem" disabled={!props.hasStudy} onClick={props.onOpenRecommendations}>Recommendations</button>
          <button role="menuitem" onClick={props.onOpenPackage}>Study package{packageBadge}</button>
          {BOTS_ENABLED && <button role="menuitem" onClick={props.onOpenBots}>Bots</button>}
          <button role="menuitem" onClick={props.onOpen3d}>{props.is3dBusy ? '3D view (building…)' : '3D view'}</button>
          <button role="menuitem" onClick={props.onOpenNodes3d}>Nodes in 3D</button>
          <button role="menuitem" disabled={exporting} onClick={exportNow}>Export PDF</button>
        </Popover>
      </div>
    </div>
  )
}
