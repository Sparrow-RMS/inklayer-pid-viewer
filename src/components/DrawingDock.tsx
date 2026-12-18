import { NodeChip } from '../design'
import { pickNodeColor } from '../lib/annotationFromNode'
import { nodeNumberOf } from '../lib/nodeRegion'
import { tip } from '../design/tooltipCopy'
import { useViewSnapshot } from '../lib/useViewSnapshot'
import type { ReviewedNode } from './ChatPanel'
import './DrawingDock.css'

/** The node tray under the drawing: one button per node, a tap flies to it. The "Nodes" toggle keeps its old job: show or hide the node marks painted on the drawing. */
export default function DrawingDock({ nodes, onShowNode, marksOn, marksDisabled, onToggleMarks }: {
  nodes: ReviewedNode[]
  /** Fly to the node, or back to the sheet when it is the active one. */
  onShowNode: (node: ReviewedNode) => void
  marksOn: boolean
  marksDisabled: boolean
  onToggleMarks: () => void
}) {
  const { active, page } = useViewSnapshot()
  const activeNumber = nodeNumberOf(active?.id)
  return (
    <div className="ds-dock sp-dock" data-tour="nodes-dock" role="toolbar" aria-label="Drawing tools">
      <button type="button" className="sp-dock-toggle" aria-pressed={marksOn} disabled={marksDisabled} onClick={onToggleMarks} data-tip={tip('toolbar.nodes', { body: 'Show or hide the node marks on the drawing.' })}>
        Nodes{nodes.length > 0 && <span className="sp-cnt">{nodes.length}</span>}
      </button>
      <div className="sp-tray" role="group" aria-label="Nodes">
        {nodes.length === 0 && <p className="sp-tray-empty">No nodes yet. Run the analysis to propose them.</p>}
        {nodes.map((n, index) => {
          const name = n.label.replace(/^N\d+\s+/, '')
          const elsewhere = n.pageIndex !== page
          return (
            <button
              key={n.nodeNumber}
              type="button"
              className="sp-tn"
              data-tour={index === 0 ? "node-first" : undefined}
              style={{ '--c': pickNodeColor(n.colorIndex) } as React.CSSProperties}
              aria-pressed={n.nodeNumber === activeNumber}
              aria-label={`N${n.nodeNumber} ${name}${elsewhere ? `, page ${n.pageIndex + 1}` : ''}`}
              data-tip={tip('node.zoom', { title: `N${n.nodeNumber} · ${name}`, body: 'Tap to zoom to this node. Tap again to go back.' })}
              onClick={() => onShowNode(n)}
            >
              <NodeChip color={pickNodeColor(n.colorIndex)}>N{n.nodeNumber}</NodeChip>
              <span className="sp-tn-name">{name}</span>
              {elsewhere && <small className="sp-tn-page">p{n.pageIndex + 1}</small>}
            </button>
          )
        })}
      </div>
    </div>
  )
}
