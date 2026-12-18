import { createContext } from 'react'

export type TourViewer = { drawing: boolean; analysed: boolean; ready: boolean; running: boolean; blocked: boolean; zoom: boolean; hideGem: boolean }
export const TourContext = createContext<{
  step: string | null
  reportViewer: (viewer: TourViewer | null) => void
} | null>(null)

export const chatTourSteps = ['chat-panel', 'chat-tabs', 'worksheet-entry', 'zoom-point']

export function hasAppDialog() {
  return [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')].some(
    (dialog) => !dialog.closest('.sp-tour-layer, [hidden]') && dialog.getClientRects().length > 0 && getComputedStyle(dialog).visibility === 'visible',
  )
}
