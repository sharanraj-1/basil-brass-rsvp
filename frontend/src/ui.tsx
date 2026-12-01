import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

/* ------------------------------------------------------------------ words
   Every status the backend uses, in the words an event manager would use. */
type Tone = 'ok' | 'warn' | 'bad' | 'accent' | 'info' | 'muted'
const S: Record<string, [string, Tone]> = {
  DRAFT: ['Not started', 'muted'], ACTIVE: ['Collecting replies', 'accent'], CLOSING: ['Closing', 'warn'], CLOSED: ['Closed', 'ok'],
  PENDING: ['Not invited yet', 'muted'], INVITED: ['Waiting for reply', 'muted'], ATTENDING: ['Coming', 'ok'], CONFIRMED: ['Seat confirmed', 'ok'],
  DECLINED: ['Not coming', 'muted'], CLARIFICATION_PENDING: ['Asked to clarify', 'warn'], NOT_ATTENDING: ['Counted as not coming', 'muted'],
  WAITLISTED: ['Waitlisted', 'warn'], NO_REPLY: ['Never replied', 'bad'],
  SENT: ['Sent', 'ok'], SIMULATED: ['Recorded (test)', 'accent'], QUEUED: ['Queued', 'muted'], SENDING: ['Sending', 'muted'], RETRY: ['Retrying', 'warn'],
  FAILED: ['Failed', 'bad'], BLOCKED: ['Not sent', 'muted'], UNKNOWN: ['Unknown', 'bad'], BOUNCED: ['Bounced', 'bad'],
  MATCHED: ['Read', 'ok'], UNMATCHED: ['Not matched', 'bad'], LATE: ['After deadline', 'warn'], IGNORED: ['Ignored', 'muted'], BOUNCE: ['Bounce', 'bad'], NOT_ACTIVE: ['Before start', 'muted'],
}
export const label = (s: string) => S[s]?.[0] ?? human(s)
export const human = (s: string) => s.charAt(0) + s.slice(1).toLowerCase().replace(/_/g, ' ')

const TONE: Record<Tone, string> = {
  ok: 'text-ok bg-ok/12', warn: 'text-warn bg-warn/12', bad: 'text-bad bg-bad/12', accent: 'text-accent bg-accent/14', info: 'text-info bg-info/14', muted: 'text-soft bg-raise',
}
const DOT: Record<Tone, string> = { ok: 'bg-ok', warn: 'bg-warn', bad: 'bg-bad', accent: 'bg-accent', info: 'bg-info', muted: 'bg-soft/60' }

export function Status({ s }: { s: string }) {
  const t = S[s]?.[1] ?? 'muted'
  return <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12.5px] font-semibold whitespace-nowrap ${TONE[t]}`}><span className={`size-1.5 rounded-full ${DOT[t]}`} />{label(s)}</span>
}
export function Tag({ children, tone = 'muted' }: { children: ReactNode; tone?: Tone }) {
  return <span className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[12px] font-semibold whitespace-nowrap ${TONE[tone]}`}>{children}</span>
}
/** Kept for older call sites. */
export const Badge = ({ children, tone }: { children: string; tone?: Tone }) => tone ? <Tag tone={tone}>{children}</Tag> : <Status s={children} />

/* ------------------------------------------------------------------ icons (stroke, 24px grid) */
const P: Record<string, string> = {
  home: 'M3 11l9-7 9 7M5 10v10h5v-6h4v6h5V10',
  plus: 'M12 5v14M5 12h14',
  grid: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  users: 'M16 19v-1.5a3.5 3.5 0 00-3.5-3.5h-5A3.5 3.5 0 004 17.5V19M10 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM20 19v-1.5a3.5 3.5 0 00-2.5-3.35M15.5 4.15a3.5 3.5 0 010 6.7',
  chat: 'M21 12a8 8 0 01-11.6 7.1L4 20l1-4.6A8 8 0 1121 12z',
  mail: 'M4 6h16v12H4zM4 7l8 6 8-6',
  file: 'M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8zM14 3v5h5M9 13h6M9 17h6',
  list: 'M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  x: 'M6 6l12 12M18 6L6 18',
  clock: 'M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2',
  alert: 'M12 9v4M12 17h.01M10.3 3.9L2.4 18a2 2 0 001.7 3h15.8a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z',
  star: 'M12 3.5l2.6 5.3 5.9.9-4.25 4.1 1 5.8L12 16.9 6.75 19.6l1-5.8L3.5 9.7l5.9-.9z',
  upload: 'M12 15V4M7.5 8.5L12 4l4.5 4.5M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3',
  download: 'M12 4v11M7.5 10.5L12 15l4.5-4.5M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3',
  send: 'M21 3L10 14M21 3l-7 18-4-7-7-4z',
  spark: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  search: 'M11 18a7 7 0 100-14 7 7 0 000 14zM20 20l-4-4',
  menu: 'M4 7h16M4 12h16M4 17h16',
  arrow: 'M5 12h14M13 6l6 6-6 6',
  back: 'M19 12H5M11 6l-6 6 6 6',
  edit: 'M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4',
  calendar: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4',
  utensils: 'M7 3v8M5 3v5a2 2 0 004 0V3M7 11v10M17 3c-1.7 0-3 2-3 5s1 4 3 4v9',
  refresh: 'M20 11a8 8 0 00-14.9-3M4 4v4h4M4 13a8 8 0 0014.9 3M20 20v-4h-4',
  sun: 'M12 3v2M12 19v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M3 12h2M19 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4M12 16a4 4 0 100-8 4 4 0 000 8z',
  moon: 'M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z',
  help: 'M9.1 9a3 3 0 015.8 1c0 2-3 3-3 3M12 17h.01M12 21a9 9 0 100-18 9 9 0 000 18z',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
}
export function Icon({ name, size = 18, className = '' }: { name: keyof typeof P | string; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className={`shrink-0 ${className}`} aria-hidden>
      <path d={P[name] ?? ''} />
    </svg>
  )
}

/* ------------------------------------------------------------------ brand */
export function Logo({ size = 40, word = true, sway = false }: { size?: number; word?: boolean; sway?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <img src="/logo.svg" width={size} height={size} alt={word ? '' : 'Basil & Brass'} className={`shrink-0 drop-shadow-[0_6px_14px_rgba(232,183,90,.25)] ${sway ? 'logo-sway' : ''}`} />
      {word && (
        <span className="leading-none">
          <span className="brand block text-[19px] font-semibold">Basil <span className="text-brass italic">&amp;</span> Brass</span>
          <span className="block text-[11.5px] text-soft mt-1 tracking-[0.08em]">RSVP desk</span>
        </span>
      )}
    </span>
  )
}

/** A styled confirmation instead of the browser's plain pop-up. */
export function Confirm({ open, title, children, confirm, danger, busy, onConfirm, onCancel }: {
  open: boolean; title: string; children: ReactNode; confirm: string; danger?: boolean; busy?: boolean; onConfirm: () => void; onCancel: () => void
}) {
  useEffect(() => {
    if (!open) return
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [open, onCancel])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 grid place-items-center p-4" role="alertdialog" aria-modal="true" aria-label={title}>
      <div className="fade absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onCancel} />
      <div className="pop card relative w-full max-w-md p-6">
        <h2 className="text-[18px] font-bold">{title}</h2>
        <div className="text-soft mt-2">{children}</div>
        <div className="flex justify-end gap-2 mt-6">
          <button className="btn btn-ghost" onClick={onCancel} autoFocus>Cancel</button>
          <button className={`btn ${danger ? 'btn-danger' : 'btn-accent'}`} disabled={busy} onClick={onConfirm}>{busy ? 'Working…' : confirm}</button>
        </div>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ light / dark */
export function useTheme() {
  const [theme, set] = useState<'dark' | 'light'>(() => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'))
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try { localStorage.setItem('bb-theme', theme) } catch { /* storage blocked: choice lasts this visit */ }
  }, [theme])
  return [theme, () => set(t => (t === 'dark' ? 'light' : 'dark'))] as const
}

/* ------------------------------------------------------------------ pop-up notifications */
export type Toast = { id?: number; title: string; text?: string; tone?: Tone; icon?: string; to?: string; meta?: string; action?: { label: string; run: () => void } }
let toastSeq = 0
export const toast = (t: Toast) => window.dispatchEvent(new CustomEvent<Toast>('bb-toast', { detail: { ...t, id: ++toastSeq } }))

export function Toaster() {
  const [items, setItems] = useState<Toast[]>([])
  useEffect(() => {
    const on = (e: Event) => {
      const t = (e as CustomEvent<Toast>).detail
      setItems(x => [...x.slice(-3), t])
      setTimeout(() => setItems(x => x.filter(y => y.id !== t.id)), 7000)
    }
    window.addEventListener('bb-toast', on)
    return () => window.removeEventListener('bb-toast', on)
  }, [])
  const close = (id?: number) => setItems(x => x.filter(y => y.id !== id))
  return (
    <div className="fixed z-[60] bottom-4 right-4 left-4 sm:left-auto sm:w-[380px] flex flex-col gap-2" aria-live="polite">
      {items.map(t => {
        const tone = t.tone ?? 'accent'
        const body = (
          <>
            <span className={`grid place-items-center size-9 shrink-0 rounded-xl ${TONE[tone]}`}><Icon name={t.icon ?? 'chat'} size={17} /></span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold text-[14px]">{t.title}</span>
              {t.text && <span className="block text-[13.5px] text-ink/85">{t.text}</span>}
              {t.meta && <span className="block text-[12px] text-soft mt-0.5 truncate">{t.meta}</span>}
            </span>
          </>
        )
        return (
          <div key={t.id} className="pop card flex items-start gap-3 p-3.5 pr-2 shadow-[0_18px_40px_-12px_rgba(0,0,0,.8)]">
            {t.to ? <Link to={t.to} onClick={() => close(t.id)} className="flex items-start gap-3 min-w-0 flex-1">{body}</Link> : <div className="flex items-start gap-3 min-w-0 flex-1">{body}</div>}
            {t.action && <button className="btn btn-small self-center" onClick={() => { close(t.id); t.action!.run() }}>{t.action.label}</button>}
            <button className="btn btn-ghost btn-small !px-1.5" onClick={() => close(t.id)} aria-label="Dismiss"><Icon name="x" size={15} /></button>
          </div>
        )
      })}
    </div>
  )
}

/** "Coming with 2 guests · Vegan" from a reply reading. */
export function readingText(r: { attendance?: string | null; plus_ones?: number | null; dietary?: string[] } | null) {
  if (!r) return ''
  const a = r.attendance === 'ATTENDING' ? (r.plus_ones ? `Coming with ${r.plus_ones} guest${r.plus_ones > 1 ? 's' : ''}` : 'Coming')
    : r.attendance === 'NOT_ATTENDING' ? 'Not coming' : r.attendance === 'UNSURE' ? 'Not sure yet' : 'Didn’t say if coming'
  return [a, ...(r.dietary ?? [])].join(' · ')
}

/* ------------------------------------------------------------------ layout pieces */
export function PageHeader({ title, sub, back, children }: { title: ReactNode; sub?: ReactNode; back?: { to: string; label: string }; children?: ReactNode }) {
  return (
    <header className="mb-8">
      {back && <Link to={back.to} className="inline-flex items-center gap-1.5 text-sm text-soft hover:text-ink mb-3"><Icon name="back" size={15} />{back.label}</Link>}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-[26px] sm:text-[30px] font-bold tracking-[-0.02em] leading-tight">{title}</h1>
          {sub && <div className="mt-1.5 text-soft">{sub}</div>}
        </div>
        {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
      </div>
    </header>
  )
}

export function Card({ title, icon, action, children, className = '', pad = true }: { title?: ReactNode; icon?: string; action?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={`card min-w-0 ${className}`}>
      {title && (
        <div className="flex items-center justify-between gap-3 px-5 pt-4 pb-3">
          <h2 className="flex items-center gap-2 text-[15px] font-semibold">{icon && <Icon name={icon} size={17} className="text-soft" />}{title}</h2>
          {action}
        </div>
      )}
      <div className={pad ? 'px-5 pb-5' : ''}>{children}</div>
    </section>
  )
}

const STAT_TONE = { ok: 'text-ok bg-ok/12', warn: 'text-warn bg-warn/12', bad: 'text-bad bg-bad/12', accent: 'text-accent bg-accent/14', info: 'text-info bg-info/14', muted: 'text-soft bg-raise' }
export function Stat({ label: l, value, sub, icon, tone = 'accent', to, onClick, children }: { label: string; value: ReactNode; sub?: ReactNode; icon: string; tone?: Tone; to?: string; onClick?: () => void; children?: ReactNode }) {
  const body = (
    <>
      <div className="flex items-center justify-between gap-3">
        <span className="text-sm text-soft font-medium">{l}</span>
        <span className={`grid place-items-center size-9 rounded-xl ${STAT_TONE[tone]}`}><Icon name={icon} size={18} /></span>
      </div>
      <div className="text-[30px] font-bold tracking-[-0.02em] leading-none mt-2">{value}</div>
      {sub && <div className="text-[13px] text-soft mt-2">{sub}</div>}
      {children}
    </>
  )
  const cls = `card tile-${tone} p-4 sm:p-5 text-left block w-full`
  if (to) return <Link to={to} className={`${cls} card-hover`}>{body}</Link>
  if (onClick) return <button onClick={onClick} className={`${cls} card-hover`}>{body}</button>
  return <div className={cls}>{body}</div>
}

export function Progress({ value, max, tone = 'accent', className = '' }: { value: number; max: number; tone?: Tone; className?: string }) {
  const pct = max ? Math.min(100, Math.round((100 * value) / max)) : 0
  return (
    <div className={`h-2 rounded-full bg-raise overflow-hidden ${className}`} role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={max}>
      <div className={`bar h-full rounded-full ${DOT[tone]}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

export function Avatar({ name, vip }: { name: string; vip?: boolean }) {
  const ini = name.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase()
  return (
    <span className="relative inline-grid place-items-center size-9 shrink-0 rounded-full bg-raise-2 text-[13px] font-bold text-ink">
      {ini}
      {vip && <span className="absolute -right-1 -bottom-1 grid place-items-center size-4 rounded-full bg-warn text-ground" title="VIP"><Icon name="star" size={10} /></span>}
    </span>
  )
}

export function Notice({ tone = 'warn', children, icon }: { tone?: Tone; children: ReactNode; icon?: string }) {
  return <div className={`flex items-start gap-2.5 rounded-xl px-4 py-3 ${TONE[tone]}`}>{icon && <Icon name={icon} className="mt-0.5" />}<div className="text-ink/95">{children}</div></div>
}

export function Empty({ icon = 'list', title, children }: { icon?: string; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center text-center px-6 py-12">
      <span className="grid place-items-center size-12 rounded-2xl bg-raise text-soft mb-3"><Icon name={icon} size={22} /></span>
      <p className="font-semibold">{title}</p>
      {children && <div className="text-soft mt-1 max-w-[42ch]">{children}</div>}
    </div>
  )
}

export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  useEffect(() => {
    if (!open) return
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true">
      <div className="fade absolute inset-0 bg-black/50" onClick={onClose} />
      <aside className="drawer absolute right-0 top-0 h-full w-full max-w-[520px] bg-surface border-l border-line overflow-y-auto">
        <div className="sticky top-0 z-10 flex items-center justify-between gap-3 px-6 py-4 bg-surface/95 backdrop-blur border-b border-line">
          <div className="min-w-0 font-semibold text-[17px]">{title}</div>
          <button className="btn btn-ghost btn-small" onClick={onClose} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div className="px-6 py-5">{children}</div>
      </aside>
    </div>
  )
}

export function Loading() {
  return <div className="flex items-center gap-2 text-soft py-10"><span className="size-2 rounded-full bg-accent live-dot" />Loading…</div>
}

/* ------------------------------------------------------------------ time */
export function ago(iso: string | null | undefined) {
  if (!iso) return '—'
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
}
export function useNow(ms = 1000) {
  const [now, set] = useState(Date.now())
  useEffect(() => { const id = setInterval(() => set(Date.now()), ms); return () => clearInterval(id) }, [ms])
  return now
}
export function left(iso: string | null, now: number) {
  if (!iso) return ''
  const ms = new Date(iso).getTime() - now
  if (ms <= 0) return 'closing now'
  const h = Math.floor(ms / 3600000), m = Math.floor((ms % 3600000) / 60000), s = Math.floor((ms % 60000) / 1000)
  return h ? `${h}h ${m}m left` : `${m}m ${String(s).padStart(2, '0')}s left`
}

/** Fetch + periodic refresh. */
export function usePoll<T>(fn: () => Promise<T>, ms = 4000, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => fn().then(d => { setData(d); setError(null) }).catch(e => setError(String(e.message || e))), deps)
  useEffect(() => {
    load()
    if (!ms) return
    const id = setInterval(load, ms)
    return () => clearInterval(id)
  }, [load, ms])
  return { data, error, reload: load }
}
