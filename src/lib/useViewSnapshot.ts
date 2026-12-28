import { useSyncExternalStore } from 'react'
import { getViewSnapshot, subscribeZoom } from './viewportZoom'

/** The live zoom of the drawing: real scale against fit, the active region, the page in view. */
export const useViewSnapshot = () => useSyncExternalStore(subscribeZoom, getViewSnapshot)
