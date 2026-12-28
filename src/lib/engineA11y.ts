// inklayer-react renders five icon buttons with no accessible name and gives no prop to set one (revamp-notes/tooltip-gaps.md).
// This names them in stage order: Search, Comments (header), Zoom out, Zoom in, Fill colour.
// shortcut: matched by order, so it only acts when exactly these five are unnamed; re-check after an inklayer-react upgrade.
const NAMES = ['Search', 'Comments', 'Zoom out', 'Zoom in', 'Fill colour']
const hasName = (b: HTMLElement) => b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent?.trim()

export function patchEngineButtonNames(stage: HTMLElement): () => void {
  let frame = 0
  const run = () => {
    frame = 0
    const bare = [...stage.querySelectorAll<HTMLButtonElement>('button.rt-BaseButton')].filter((b) => !b.closest('.viewer-toolbar') && !hasName(b))
    if (bare.length !== 5) return
    bare.forEach((b, i) => b.setAttribute('aria-label', NAMES[i]))
  }
  const mo = new MutationObserver(() => { frame ||= requestAnimationFrame(run) })
  mo.observe(stage, { childList: true, subtree: true })
  run()
  return () => { mo.disconnect(); cancelAnimationFrame(frame) }
}
