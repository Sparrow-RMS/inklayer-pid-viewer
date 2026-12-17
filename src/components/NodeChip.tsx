import type { CSSProperties } from 'react'
import { pickNodeColor } from '../lib/annotationFromNode'
import './NodeChip.css'

/** "N3" in the node's colour on the drawing: tinted fill over whatever surface it sits on, solid border, text in the host's colour (readable in light and dark). */
export default function NodeChip({ nodeNumber, colorIndex }: { nodeNumber: number; colorIndex: number }) {
  return (
    <span className="node-chip" style={{ '--chip': pickNodeColor(colorIndex) } as CSSProperties}>
      N{nodeNumber}
    </span>
  )
}
