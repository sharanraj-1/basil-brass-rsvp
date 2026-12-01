import { useEffect, useRef, useState } from 'react'
import { BrowserRouter, Link, NavLink, Route, Routes, matchPath, useLocation } from 'react-router-dom'
import { api, setToken, type EventSummary, type Health } from './api'
import Home from './pages/Home'
import NewEvent from './pages/NewEvent'
import EventPage from './pages/event/EventPage'
import { Icon, Logo, Toaster, left, readingText, toast, useNow, usePoll, useTheme } from './ui'
import { Tour, tourSeen } from './tour'

export const SECTIONS = [
  { path: '', label: 'Overview', icon: 'grid' },
  { path: '/guests', label: 'Guests', icon: 'users' },
  { path: '/replies', label: 'Replies', icon: 'chat' },
  { path: '/emails', label: 'Emails sent', icon: 'mail' },
  { path: '/report', label: 'Final report', icon: 'file' },
  { path: '/activity', label: 'Activity log', icon: 'list' },
]

const DOT: Record<string, string> = { ACTIVE: 'bg-accent live-dot', DRAFT: 'bg-soft/50', CLOSING: 'bg-warn', CLOSED: 'bg-ok' }

function Sidebar({ health, events, onNavigate, onTour }: { health: Health | null; events: EventSummary[]; onNavigate: () => void; onTour: () => void }) {
  const { pathname } = useLocation()
  const now = useNow()
  const [theme, toggleTheme] = useTheme()
  const open = matchPath('/events/:code/*', pathname)?.params.code
  const row = (active: boolean) => `flex items-center gap-3 rounded-lg px-3 py-2 text-[14px] font-medium transition-colors ${active ? 'bg-gradient-to-r from-accent/20 to-accent/5 text-ink shadow-[inset_2px_0_0_var(--color-accent)]' : 'text-soft hover:text-ink hover:bg-raise'}`
  const live = health?.email_mode === 'live'
  const ai = health?.interpreter.startsWith('llm')
  return (
    <nav aria-label="Main" className="flex flex-col h-full">
      <Link to="/" onClick={onNavigate} className="px-1 pb-6" aria-label="Basil & Brass home"><Logo size={44} sway /></Link>
      <Link to="/new" onClick={onNavigate} data-tour="new" className="btn btn-accent w-full mb-5"><Icon name="plus" size={16} />New event</Link>
      <NavLink to="/" end onClick={onNavigate} className={({ isActive }) => row(isActive)}><Icon name="home" />Home</NavLink>

      <p className="px-3 mt-6 mb-2 text-[12px] font-semibold text-soft/80">Your events</p>
      <ul data-tour="events" className="space-y-0.5 overflow-y-auto min-h-0 flex-1 -mx-1 px-1 pb-4">
        {events.length === 0 && <li className="px-3 py-2 text-sm text-soft">No events yet</li>}
        {events.map(e => {
          const isOpen = open === e.event_code
          return (
            <li key={e.event_code}>
              <Link to={`/events/${e.event_code}`} onClick={onNavigate} className={`${row(false)} ${isOpen ? '!text-ink' : ''}`}>
                <span className={`size-2 rounded-full shrink-0 ${DOT[e.status]}`} aria-hidden />
                <span className="truncate">{e.name}</span>
                {e.attention.length > 0 && e.status !== 'CLOSED' && <span className="ml-auto size-2 rounded-full bg-bad shrink-0" title="Needs attention" />}
              </Link>
              {e.status !== 'DRAFT' && <SeatLine e={e} now={now} />}
              {isOpen && (
                <ul className="mt-0.5 mb-2 ml-4 pl-3 border-l border-line space-y-0.5">
                  {SECTIONS.map(s => (
                    <li key={s.path}>
                      <NavLink end to={`/events/${e.event_code}${s.path}`} onClick={onNavigate} className={({ isActive }) => row(isActive)}>
                        <Icon name={s.icon} size={16} />{s.label}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ul>

      {(
        <div className="flex gap-2 mb-2">
          <button className="btn btn-small flex-1" onClick={onTour}><Icon name="help" size={14} />Quick tour</button>
          <button className="btn btn-small" onClick={toggleTheme} aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'} title={theme === 'dark' ? 'Light mode' : 'Dark mode'}>
            <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={15} />{theme === 'dark' ? 'Light' : 'Dark'}
          </button>
        </div>
      )}
      {health && <MailAccount h={health} />}
      {health && (
        <div data-tour="status" className="rounded-xl bg-raise/70 border border-line p-3 text-[12.5px] space-y-1.5">
          <p className="flex items-center gap-2"><span className={`size-2 rounded-full ${live ? 'bg-ok' : 'bg-warn'}`} />{live ? (health.live_email_ready ? 'Live email: real emails are sent' : 'Live email not set up') : 'Test mode: emails are recorded, not sent'}</p>
          <p className="flex items-center gap-2"><Icon name="spark" size={14} className={ai ? 'text-info' : 'text-soft'} />{ai ? `Replies read by ${health.interpreter.includes('gemini') ? 'Gemini' : 'Claude'} AI` : 'Replies read by smart rules'}</p>
          <p className="flex items-center gap-2"><span className={`size-2 rounded-full ${health.worker.alive ? 'bg-ok live-dot' : 'bg-bad'}`} />{health.worker.alive ? 'Reminders and deadlines running' : 'Scheduler stopped'}</p>
        </div>
      )}
    </nav>
  )
}

/** Seats used and time left, small enough to sit under the event's name. */
function SeatLine({ e, now }: { e: EventSummary; now: number }) {
  const closed = e.status === 'CLOSED'
  const seats = closed ? e.confirmed_headcount : e.requested_seats
  const pct = Math.min(100, Math.round((100 * seats) / Math.max(1, e.venue_capacity)))
  const over = !closed && seats > e.venue_capacity
  return (
    <div className="ml-8 mr-3 -mt-0.5 mb-1.5">
      <div className="h-1 rounded-full bg-raise overflow-hidden"><div className={`bar h-full rounded-full ${over ? 'bg-warn' : closed ? 'bg-ok' : 'bg-accent'}`} style={{ width: `${pct}%` }} /></div>
      <p className="flex justify-between gap-2 text-[11.5px] text-soft mt-1">
        <span>{seats}/{e.venue_capacity} seats</span>
        <span className={e.status === 'ACTIVE' ? 'text-accent' : ''}>{e.status === 'ACTIVE' ? left(e.closes_at, now) : 'closed'}</span>
      </p>
    </div>
  )
}

/** The Gmail account that sends invitations (OAuth mode): connect, see, disconnect. */
function MailAccount({ h }: { h: Health }) {
  const [busy, setBusy] = useState(false)
  if (h.email_auth !== 'oauth') return null
  async function connect() {
    setBusy(true)
    try { window.location.href = (await api<{ url: string }>('/api/oauth/google/start')).url }
    catch (e) { toast({ title: 'Could not start Google sign-in', text: (e as Error).message, tone: 'bad', icon: 'alert' }); setBusy(false) }
  }
  async function disconnect() {
    await api('/api/oauth/google/disconnect', { method: 'POST' })
    toast({ title: 'Gmail disconnected', text: 'No more emails will be sent until you connect again.', tone: 'muted', icon: 'mail' })
  }
  return (
    <div className="rounded-xl border border-line bg-raise/70 p-3 mb-2 text-[12.5px]">
      {h.email_account ? (
        <>
          <p className="flex items-center gap-2"><span className="size-2 rounded-full bg-ok" />Sending from</p>
          <p className="font-semibold text-[13px] truncate mt-0.5" title={h.email_account}>{h.email_account}</p>
          {h.recipient_allowlist.length > 0 && <p className="text-soft mt-1">Real email only reaches: {h.recipient_allowlist.join(', ')}</p>}
          <button className="text-soft hover:text-ink mt-1.5 underline underline-offset-2" onClick={disconnect}>Disconnect</button>
        </>
      ) : (
        <>
          <p className="font-semibold text-[13px]">Connect a Gmail account</p>
          <p className="text-soft mt-0.5 mb-2">{h.oauth_configured ? 'Sign in with Google to send invitations from it. No password is stored.' : 'Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to backend/.env, then restart.'}</p>
          <button className="btn btn-accent btn-small w-full" disabled={busy || !h.oauth_configured} onClick={connect}><Icon name="mail" size={14} />{busy ? 'Opening Google…' : 'Connect Gmail'}</button>
        </>
      )}
    </div>
  )
}

function TokenGate({ onSave }: { onSave: () => void }) {
  const [v, setV] = useState('')
  return (
    <div className="max-w-sm mx-auto mt-24 card p-6">
      <h2 className="text-xl font-bold mb-1">Access token required</h2>
      <p className="text-soft mb-4">This workspace is protected. Enter the access token you were given.</p>
      <input className="field mb-3" type="password" value={v} onChange={e => setV(e.target.value)} aria-label="Access token" />
      <button className="btn btn-accent" onClick={() => { setToken(v); onSave() }}>Continue</button>
    </div>
  )
}

type Live = { id: number; action: string; event_code: string; event_name: string; guest_code: string | null; guest_name: string | null
  reading: { attendance: string | null; plus_ones: number | null; needs_clarification: boolean | null; confidence: number | null; dietary: string[] } | null; headcount: number | null }

/** Watches for new activity and turns it into pop-ups, wherever you are in the app. */
function useLiveFeed() {
  const last = useRef(-1)
  useEffect(() => {
    let alive = true
    const tick = async () => {
      try {
        const r = await api<{ last: number; items: Live[] }>(`/api/activity?after=${last.current}`)
        if (!alive) return
        if (last.current >= 0) r.items.forEach(show)
        last.current = r.last
      } catch { /* offline for a moment: try again next tick */ }
    }
    tick()
    const id = setInterval(tick, 4000)
    return () => { alive = false; clearInterval(id) }
  }, [])
}

/** On serverless hosting nothing runs between requests, so the open app nudges the scheduler (throttled server-side). */
function useServerTick() {
  useEffect(() => {
    const nudge = () => { api('/api/tick', { method: 'POST' }).catch(() => { /* next nudge will retry */ }) }
    nudge()
    const id = setInterval(nudge, 20000)
    return () => clearInterval(id)
  }, [])
}

function show(i: Live) {
  const at = `/events/${i.event_code}`
  if (i.action === 'reply_interpreted') {
    const r = i.reading
    const check = !!r && (!!r.needs_clarification || Number(r.confidence) < 0.8)
    toast({ title: `${i.guest_name ?? i.guest_code} replied`, text: check ? `${readingText(r)} · please check` : readingText(r), meta: i.event_name,
      tone: check ? 'warn' : r?.attendance === 'ATTENDING' ? 'ok' : 'muted', icon: check ? 'alert' : 'chat', to: `${at}?guest=${i.guest_code}` })
  } else if (i.action === 'event_closed') {
    toast({ title: `RSVP closed: ${i.event_name}`, text: `Final headcount ${i.headcount} sent to the host`, tone: 'ok', icon: 'file', to: `${at}/report` })
  } else if (i.action === 'email_failed') {
    toast({ title: 'An email could not be delivered', text: i.guest_name ? `To ${i.guest_name}` : undefined, meta: i.event_name, tone: 'bad', icon: 'alert', to: `${at}/emails` })
  } else if (i.action === 'vip_escalated') {
    toast({ title: `VIP never replied: ${i.guest_name}`, text: 'Flagged to the host, not counted', meta: i.event_name, tone: 'bad', icon: 'star', to: `${at}/report` })
  }
}

function Shell() {
  useLiveFeed()
  useServerTick()
  const [tour, setTour] = useState(false)
  useEffect(() => { if (!tourSeen()) setTour(true) }, [])
  useEffect(() => {
    const q = new URLSearchParams(window.location.search)
    const ok = q.get('gmail_connected'), bad = q.get('gmail_error')
    if (ok) toast({ title: 'Gmail connected', text: `Invitations will be sent from ${ok}`, tone: 'ok', icon: 'check' })
    if (bad) toast({ title: 'Gmail not connected', text: bad, tone: 'bad', icon: 'alert' })
    if (ok || bad) window.history.replaceState({}, '', window.location.pathname)
  }, [])
  const { data: health } = usePoll(() => api<Health>('/api/health'), 10000)
  const { data: events, error } = usePoll(() => api<EventSummary[]>('/api/events'), 5000)
  const [, force] = useState(0)
  const [drawer, setDrawer] = useState(false)
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0); setDrawer(false) }, [pathname])
  const needToken = !!health?.auth_required && !!error && error.includes('token')

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[260px_1fr]">
      <div className="backdrop" aria-hidden><span /><span /><span /><span /></div>
      <div className="lg:hidden flex items-center justify-between gap-3 px-4 py-3 bg-surface/90 backdrop-blur border-b border-line sticky top-0 z-30">
        <Link to="/" aria-label="Basil & Brass home"><Logo size={34} /></Link>
        <div className="flex gap-2">
          <Link to="/new" className="btn btn-accent btn-small"><Icon name="plus" size={15} />New</Link>
          <button className="btn btn-small" aria-expanded={drawer} aria-label="Menu" onClick={() => setDrawer(d => !d)}><Icon name={drawer ? 'x' : 'menu'} /></button>
        </div>
      </div>
      <aside className={`${drawer ? 'block' : 'hidden'} lg:block bg-surface/85 backdrop-blur-xl border-r border-line px-4 py-6 lg:sticky lg:top-0 lg:h-dvh fixed inset-x-0 top-[59px] bottom-0 z-20 lg:inset-auto overflow-y-auto`}>
        <Sidebar health={health} events={events ?? []} onNavigate={() => setDrawer(false)} onTour={() => { setDrawer(false); setTour(true) }} />
      </aside>
      <Toaster />
      {tour && <Tour onClose={() => setTour(false)} />}
      <main className="min-w-0 px-4 sm:px-8 xl:px-10 py-7 lg:py-9 max-w-[1440px] w-full mx-auto">
        {needToken ? <TokenGate onSave={() => force(x => x + 1)} /> : (
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/new" element={<NewEvent health={health} />} />
            <Route path="/events/:code/*" element={<EventPage health={health} />} />
          </Routes>
        )}
      </main>
    </div>
  )
}

export default function App() {
  return <BrowserRouter><Shell /></BrowserRouter>
}
