import type { MouseEvent, PointerEvent } from 'react'

// Close only when the press started AND ended on the backdrop itself. Closing on
// pointerdown alone removes the backdrop before the touch's click, and that click
// then lands on whatever sits underneath (iPad tap-through). One pointer at a time.
let downOnBackdrop = false

export function backdropClose(onClose: () => void) {
  return {
    onPointerDown: (e: PointerEvent) => {
      downOnBackdrop = e.target === e.currentTarget
    },
    onClick: (e: MouseEvent) => {
      const close = downOnBackdrop && e.target === e.currentTarget
      downOnBackdrop = false
      if (close) onClose()
    },
  }
}
