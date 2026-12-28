import { useCallback, useState } from 'react'
import { ApiError, generateWorksheet, type GenerateResult } from './hazopApi'

/** Where one node's Generate stands. Lives above the worksheet modal so closing it does not lose it. */
export interface GenerateState {
  status: 'running' | 'busy' | 'done' | 'failed'
  result?: GenerateResult
  error?: string
}

/** Generate per study + node; `busy` means the server refused with 423 (someone else is generating it). */
export function useWorksheetGeneration(studyId: string | null, onSettled: () => void) {
  const [states, setStates] = useState<Record<string, GenerateState>>({})
  const set = useCallback((key: string, state: GenerateState | null) => {
    setStates((prev) => {
      const { [key]: _gone, ...rest } = prev
      return state ? { ...rest, [key]: state } : rest
    })
  }, [])
  const keyOf = (nodeId: string) => `${studyId}|${nodeId}`
  const start = useCallback(
    async (nodeId: string, nodeUuid?: string) => {
      if (!studyId) return
      const key = `${studyId}|${nodeId}`
      set(key, { status: 'running' })
      try {
        set(key, { status: 'done', result: await generateWorksheet(studyId, nodeId, false, nodeUuid) })
      } catch (err) {
        set(key, { status: (err as ApiError).status === 423 ? 'busy' : 'failed', error: (err as Error).message })
      }
      onSettled()
    },
    [studyId, onSettled, set],
  )
  return {
    stateOf: (nodeId: string) => states[keyOf(nodeId)],
    start,
    clear: (nodeId: string) => set(keyOf(nodeId), null),
  }
}
