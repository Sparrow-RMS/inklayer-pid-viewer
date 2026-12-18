import { useRef, useState, type DragEvent } from 'react'
import type { SavedDrawing } from '../lib/libraryApi'
import type { ActiveRun } from '../lib/runPipeline'
import { DENIED, useRole } from '../lib/role'
import Icon from './Icon'
import RecentDrawings from './RecentDrawings'
import './UploadScreen.css'

export interface UploadScreenProps {
  onFile: (file: File) => void
  /** Reopens a drawing already analysed (RecentDrawings). */
  onOpenSaved?: (drawing: SavedDrawing) => void
  openingSaved?: string | null
  openSavedError?: string | null
  /** Follows a drawing that is still being analysed; refreshKey changes when such a run ends. */
  onFollowRun?: (run: ActiveRun) => void
  refreshKey?: number
  /** Opens the Bots panel: the HAZOP team, which needs no drawing to set up. */
  onManageBots?: () => void
}

// Shown in place of the viewer until a PDF is opened: a new upload, or one of
// the drawings already analysed.
export default function UploadScreen({ onFile, onOpenSaved, openingSaved = null, openSavedError = null, onFollowRun, refreshKey = 0, onManageBots }: UploadScreenProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const { isAdmin } = useRole()

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files[0]
    if (file && isAdmin) onFile(file)
  }

  return (
    <div className="upload-screen ds-start" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
      <div className="ds-start-body">
        <div className="upload-inner">
          <section
            className={`ds-drop${dragging && isAdmin ? ' is-dragging' : ''}`}
            aria-labelledby="upload-title"
            data-tour="upload"
            data-tip={isAdmin ? undefined : DENIED}
            onDragEnter={() => { if (isAdmin) setDragging(true) }}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false)
            }}
          >
            <Icon name="doc" />
            <h1 className="ds-title" id="upload-title">Open a P&amp;ID drawing</h1>
            <p className="ds-meta">{isAdmin ? (dragging ? 'Release to open the PDF.' : 'Drop a PDF here, or choose a file.') : 'Only admins can open a new PDF.'}</p>
            <button
              className="ds-btn ds-btn--primary"
              type="button"
              disabled={!isAdmin}
              data-tip={isAdmin ? undefined : DENIED}
              onClick={() => inputRef.current?.click()}
            >
              Choose PDF
            </button>
            <input
              ref={inputRef}
              type="file"
              accept="application/pdf"
              hidden
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file && isAdmin) onFile(file)
                e.target.value = ''
              }}
            />
          </section>

          {onOpenSaved && <RecentDrawings onOpen={onOpenSaved} opening={openingSaved} openError={openSavedError} onFollow={onFollowRun ?? (() => {})} refreshKey={refreshKey} />}

          {onManageBots && (
            <button className="ds-link" onClick={onManageBots} type="button">Set up Bots</button>
          )}
        </div>
      </div>
    </div>
  )
}
