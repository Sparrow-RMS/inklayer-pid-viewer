import Symbol from './Symbol'
import './SparrowLockup.css'

export const PRODUCT_VERSION = 'V4.2'
// shortcut: placeholder company link from PipelineRunDialog's COMPANY block, swap when Sparrow's page is confirmed
export const SPARROW_URL = 'https://infinity.sparrowrms.in/'

/** Header lockup: the Sparrow gem, "Sparrow RMS", and the module name under it. */
export default function SparrowLockup({ module }: { module: string }) {
  return <div className="sparrow-lockup">
    <img alt="Sparrow RMS" height={28} src="/sparrow-gem-64.png" width={28} />
    <div className="sparrow-lockup-text"><span className="sparrow-lockup-name">Sparrow RMS</span><span className="sparrow-lockup-module">{module}</span></div>
  </div>
}

/** Help > About: product name, version and a link. Opened from the profile menu. */
export function AboutDialog({ onClose }: { onClose: () => void }) {
  return <div className="dialog-backdrop" onPointerDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section aria-labelledby="about-title" aria-modal="true" className="member-dialog" role="dialog">
      <header className="dialog-header">
        <span className="dialog-icon"><Symbol>info</Symbol></span>
        <div><h2 id="about-title">About Sparrow RMS</h2><p>P&amp;ID Viewer {PRODUCT_VERSION}, a module of Sparrow RMS</p></div>
        <button aria-label="Close dialog" className="icon-button" onClick={onClose} type="button"><Symbol>close</Symbol></button>
      </header>
      <div className="dialog-form"><p><a href={SPARROW_URL} rel="noreferrer" target="_blank">{SPARROW_URL}</a></p></div>
    </section>
  </div>
}
