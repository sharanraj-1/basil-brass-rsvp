import { useEffect, useState } from 'react'
import { Icon } from './ui'

const STEPS = [
  { target: 'new', title: 'Start here', text: 'Upload your guest list as an Excel file. Every row is checked before anything is created or anyone is emailed.' },
  { target: 'events', title: 'Your events', text: 'Every event lives here. Open one to see its overview, guests, replies, emails sent and the final report.' },
  { target: 'status', title: 'Is it real?', text: 'This box tells you whether emails really go out or are only recorded (test mode), who reads the replies, and that reminders are running.' },
]
const KEY = 'bb-tour-done'

export function tourSeen() {
  try { return localStorage.getItem(KEY) === '1' } catch { return true }
}

/** Three spotlight tooltips for a first-time event manager. */
export function Tour({ onClose }: { onClose: () => void }) {
  const [i, setI] = useState(0)
  const [rect, setRect] = useState<DOMRect | null>(null)
  const step = STEPS[i]
  useEffect(() => {
    const measure = () => {
      const el = document.querySelector(`[data-tour="${step.target}"]`)
      const r = el?.getBoundingClientRect()
      setRect(r && r.width > 0 ? r : null)  // hidden (e.g. phone menu closed): show the card in the middle
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [step.target])
  const finish = () => { try { localStorage.setItem(KEY, '1') } catch { /* storage blocked: tour may show again */ } onClose() }
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') finish() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  })
  const pad = 8
  const cardStyle = rect
    ? { left: Math.min(rect.right + 18, window.innerWidth - 340), top: Math.max(16, Math.min(rect.top, window.innerHeight - 230)) }
    : { left: '50%', top: '50%', transform: 'translate(-50%, -50%)' }
  return (
    <div className="fixed inset-0 z-[70]" role="dialog" aria-modal="true" aria-label="Quick tour">
      {rect ? (
        <div className="absolute rounded-2xl ring-2 ring-accent transition-all duration-300 pointer-events-none"
          style={{ left: rect.left - pad, top: rect.top - pad, width: rect.width + pad * 2, height: rect.height + pad * 2, boxShadow: '0 0 0 9999px rgba(0,0,0,.6), 0 0 30px rgba(232,183,90,.5)' }} />
      ) : <div className="absolute inset-0 bg-black/60" />}
      <div key={i} className="pop card absolute w-[320px] p-5" style={cardStyle}>
        <p className="text-[12px] text-soft">Quick tour · {i + 1} of {STEPS.length}</p>
        <h2 className="text-[17px] font-bold mt-1 flex items-center gap-2"><Icon name="spark" size={17} className="text-accent" />{step.title}</h2>
        <p className="text-[14px] mt-1.5 text-ink/90">{step.text}</p>
        <div className="flex items-center justify-between mt-5">
          <button className="btn btn-ghost btn-small" onClick={finish}>Skip tour</button>
          <div className="flex gap-2">
            {i > 0 && <button className="btn btn-small" onClick={() => setI(i - 1)}>Back</button>}
            <button className="btn btn-accent btn-small" autoFocus onClick={() => (i < STEPS.length - 1 ? setI(i + 1) : finish())}>{i < STEPS.length - 1 ? 'Next' : 'Got it'}</button>
          </div>
        </div>
      </div>
    </div>
  )
}
