import { useSyncExternalStore } from 'react'

/** Live `matchMedia` match. The shell's width classes (1100 etc.) use the same numbers in CSS. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const mq = window.matchMedia(query)
      mq.addEventListener('change', notify)
      return () => mq.removeEventListener('change', notify)
    },
    () => window.matchMedia(query).matches,
  )
}
