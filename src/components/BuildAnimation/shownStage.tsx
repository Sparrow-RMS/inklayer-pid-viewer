import { useEffect, useState } from 'react'
import BuildAnimation, { type BuildAnimationProps } from './BuildAnimation'
import type { BuildStatus, StageIndex } from './progressModel'

/** The stage is read off characters written, which can jump several stages at once. Show each stage for at least this long, one after the other. */
export const MIN_STAGE_MS = 2500
const CATCH_UP_MS = 700 // after the build is done, the stages left go faster

/** The stage to show: it follows the reported one but moves up one at a time, never ahead of it. `status` stays 'running' until the last stage has been shown. */
export function useShownStage(reported: StageIndex, status: BuildStatus): { stage: StageIndex; status: BuildStatus } {
  const [shown, setShown] = useState<StageIndex>(reported)
  useEffect(() => {
    if (reported < shown) { setShown(reported); return } // a new run in the same box
    if (reported === shown || status === 'failed') return
    const t = setTimeout(() => setShown((s) => Math.min(4, s + 1) as StageIndex), status === 'done' ? CATCH_UP_MS : MIN_STAGE_MS)
    return () => clearTimeout(t)
  }, [reported, shown, status])
  return { stage: shown, status: status === 'done' && shown < 4 ? 'running' : status }
}

/** BuildAnimation fed through useShownStage. */
export default function PacedBuildAnimation({ stage, status, ...rest }: Omit<BuildAnimationProps, 'stage'> & { stage: StageIndex }) {
  const shown = useShownStage(stage, status)
  return <BuildAnimation {...rest} stage={shown.stage} status={shown.status} />
}
