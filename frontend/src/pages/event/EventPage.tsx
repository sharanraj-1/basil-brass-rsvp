import { useState } from 'react'
import { Link, Route, Routes, useParams, useSearchParams } from 'react-router-dom'
import { api, fmt, type EventSummary, type Guest, type Health } from '../../api'
import { Avatar, Card, Confirm, Empty, Icon, Loading, Notice, Progress, Stat, Status, left, useNow, usePoll } from '../../ui'
import { GuestDrawer, ReplyCard, ReviewBanner, ReviewQueue, TryReply, toReview, useMail, type Mail } from './shared'
import { Activity, Emails, Guests, Replies, Report } from './tabs'

export default function EventPage({ health }: { health: Health | null }) {
  const { code = '' } = useParams()
  const ev = usePoll(() => api<EventSummary>(`/api/events/${code}`), 3000, [code])
  const guests = usePoll(() => api<Guest[]>(`/api/events/${code}/guests`), 3000, [code])
  const mail = useMail(code)
  const [params, setParams] = useSearchParams()
  const open = params.get('guest')
  const [order, setOrder] = useState<string[] | null>(null)
  const [reviewing, setReviewing] = useState(false)
  if (ev.error) return <Notice tone="bad" icon="alert">{ev.error}</Notice>
  if (!ev.data) return <Loading />
  const e = ev.data
  const list = guests.data ?? []
  const reload = () => { ev.reload(); guests.reload() }
  // The panel steps through whichever list the guest was opened from (a filtered table, or everyone).
  const openGuest = (gc: string, from?: string[]) => { setOrder(from ?? null); setParams(p => { p.set('guest', gc); return p }) }
  const seq = order ?? list.map(g => g.guest_code)
  const at = open ? seq.indexOf(open) : -1
  const go = (k: number) => () => setParams(p => { p.set('guest', seq[k]); return p })
  const review = toReview(e, list, mail.data?.inbound ?? [])
  const live = health?.email_mode === 'live'

  return (
    <div key={code}>
      <Header e={e} live={live} onChange={reload} />
      <Routes>
        <Route index element={<Overview e={e} guests={list} live={live} mail={mail.data} review={review.length} onReview={() => setReviewing(true)} onOpen={openGuest} onChange={() => { reload(); mail.reload() }} />} />
        <Route path="guests" element={<Guests e={e} guests={list} onOpen={openGuest} />} />
        <Route path="replies" element={<Replies e={e} guests={list} mail={mail.data} review={review.length} onReview={() => setReviewing(true)} onOpen={openGuest} />} />
        <Route path="emails" element={<Emails code={code} />} />
        <Route path="report" element={<Report e={e} />} />
        <Route path="activity" element={<Activity code={code} />} />
      </Routes>
      {reviewing && <ReviewQueue code={code} ev={e} guests={list} inbound={mail.data?.inbound ?? []} onClose={() => setReviewing(false)} onChange={() => { reload(); mail.reload() }} />}
      {open && <GuestDrawer code={code} ev={e} guest={list.find(g => g.guest_code === open)} onChange={reload}
        nav={at >= 0 ? { index: at, total: seq.length, prev: at > 0 ? go(at - 1) : undefined, next: at < seq.length - 1 ? go(at + 1) : undefined } : undefined}
        onClose={() => setParams(p => { p.delete('guest'); return p })} />}
    </div>
  )
}

function Header({ e, live, onChange }: { e: EventSummary; live: boolean; onChange: () => void }) {
  const now = useNow()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [asking, setAsking] = useState(false)
  async function act(path: string) {
    setBusy(true); setErr(null)
    try { await api(path, { method: 'POST', body: JSON.stringify({ confirm_live: live }) }); onChange() }
    catch (x) { setErr((x as Error).message) } finally { setBusy(false); setAsking(false) }
  }
  const step = e.status === 'DRAFT' ? 1 : e.status === 'ACTIVE' ? 2 : 4
  const steps = ['Guest list uploaded', 'Invitations sent', e.status === 'ACTIVE' ? `Collecting replies · ${left(e.closes_at, now)}` : 'Collecting replies', 'Final headcount sent']
  return (
    <header className="hero px-5 py-6 sm:px-7 mb-7">
      <div className="relative z-10 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 mb-2"><Status s={e.status} /><span className="text-[13px] text-soft">{e.event_code}</span></div>
          <h1 className="brand text-[28px] sm:text-[36px] font-semibold leading-tight">{e.name}</h1>
          <p className="text-soft mt-1">{e.venue_capacity} seats · {e.invited} guests · reminders every {e.reminder_gap_minutes} min · report to {e.host_email}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {e.status === 'ACTIVE' && (
            <button className="btn" disabled={busy} onClick={() => setAsking(true)}>
              <Icon name="check" size={16} />Close RSVP now
            </button>
          )}
          {e.status === 'CLOSED' && <Link to={`/events/${e.event_code}/report`} className="btn btn-accent"><Icon name="file" size={16} />View final report</Link>}
        </div>
      </div>
      {err && <div className="relative z-10 mt-3"><Notice tone="bad" icon="alert">{err}</Notice></div>}
      <Confirm open={asking} title="Close the RSVP window now?" confirm="Close and send headcount" busy={busy}
        onCancel={() => setAsking(false)} onConfirm={() => act(`/api/events/${e.event_code}/close`)}>
        <ul className="space-y-1.5 list-disc pl-5">
          <li>Seats are given out: VIPs first, then in the order people said yes.</li>
          <li>Anyone who doesn’t fit is waitlisted and told by email.</li>
          <li>The final headcount and dietary list go to {e.host_email}.</li>
        </ul>
        <p className="mt-3 text-ink">This can’t be undone.{e.pending > 0 && ` ${e.pending} guest${e.pending > 1 ? 's' : ''} still haven’t answered.`}</p>
      </Confirm>
      <ol className="relative z-10 mt-6 grid grid-cols-2 md:grid-cols-4 gap-2" aria-label="Progress">
        {steps.map((s, i) => {
          const done = i < step || step === 4, current = i === step && step !== 4
          return (
            <li key={i} className={`flex items-center gap-2.5 rounded-xl px-3 py-2.5 border ${current ? 'border-accent/60 bg-accent/12 shadow-[0_0_24px_-8px_rgba(232,183,90,.6)]' : done ? 'border-ok/30 bg-ok/8' : 'border-line bg-surface/50'}`} aria-current={current ? 'step' : undefined}>
              <span className={`grid place-items-center size-6 shrink-0 rounded-full text-[12px] font-bold ${done ? 'bg-ok text-ground' : current ? 'bg-accent text-accent-ink' : 'bg-raise text-soft'}`}>{done ? <Icon name="check" size={13} /> : i + 1}</span>
              <span className={`text-[13px] font-medium leading-tight ${done || current ? 'text-ink' : 'text-soft'}`}>{s}</span>
            </li>
          )
        })}
      </ol>
    </header>
  )
}

/** Where to go to deal with each kind of alert. */
function fixFor(code: string, alert: string) {
  const base = `/events/${code}`
  if (alert.includes('clarification')) return `${base}/guests?filter=clarify`
  if (alert.includes('delivery')) return `${base}/emails`
  if (alert.includes('escalation')) return `${base}/report`
  if (alert.includes('capacity')) return `${base}/guests?filter=coming`
  return `${base}/guests`
}

function Overview({ e, guests, live, mail: data, review, onReview, onOpen, onChange }: { e: EventSummary; guests: Guest[]; live: boolean; mail: Mail | null; review: number; onReview: () => void; onOpen: (gc: string) => void; onChange: () => void }) {
  const mail = { data }
  const alerts = review ? e.attention.filter(a => !a.includes('clarification')) : e.attention  // the review banner already covers these
  const names = Object.fromEntries(guests.map(g => [g.guest_code, g.name]))
  const c = e.counts
  const closed = e.status === 'CLOSED'
  const seats = closed ? e.confirmed_headcount : e.requested_seats
  const over = !closed && seats > e.venue_capacity
  const base = `/events/${e.event_code}/guests?filter=`
  const vips = guests.filter(g => g.is_vip)
  const diet: Record<string, number> = {}
  guests.filter(g => ['ATTENDING', 'CONFIRMED'].includes(g.status)).forEach(g => g.dietary.forEach(d => { diet[d.label] = (diet[d.label] ?? 0) + d.count }))

  if (e.status === 'DRAFT') return <Ready e={e} live={live} onChange={onChange} />
  return (
    <div className="rise">
      {review > 0 && <ReviewBanner n={review} onReview={onReview} />}
      {alerts.length > 0 && (
        <div className="mb-5 flex flex-wrap gap-2">
          {alerts.map(a => (
            <Link key={a} to={fixFor(e.event_code, a)} className="inline-flex items-center gap-2 rounded-xl border border-bad/30 bg-bad/10 px-3.5 py-2 text-[14px] hover:bg-bad/15 transition-colors">
              <Icon name="alert" size={15} className="text-bad" />{a}<span className="text-soft">· view</span><Icon name="arrow" size={14} className="text-soft" />
            </Link>
          ))}
        </div>
      )}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3 sm:gap-4 mb-6">
        <Stat label={closed ? 'Seats confirmed' : 'Seats requested'} icon="users" tone={over ? 'warn' : 'ok'} to={`${base}coming`}
          value={<>{seats}<span className="text-[18px] text-soft font-semibold"> / {e.venue_capacity}</span></>}
          sub={over ? `Over by ${seats - e.venue_capacity}: latest replies go on the waitlist` : `${Math.max(0, e.venue_capacity - seats)} seats still free`}>
          <Progress value={seats} max={e.venue_capacity} tone={over ? 'warn' : 'ok'} className="mt-3" />
        </Stat>
        <Stat label="Coming" icon="check" tone="ok" to={`${base}coming`} value={closed ? (c.CONFIRMED ?? 0) : (c.ATTENDING ?? 0)} sub={`guests, bringing ${e.plus_ones} more`} />
        <Stat label="Not coming" icon="x" tone="muted" to={`${base}not-coming`} value={(c.DECLINED ?? 0) + (c.NOT_ATTENDING ?? 0)} sub="declined or opted out" />
        <Stat label={closed ? 'Never replied' : 'Waiting for reply'} icon="clock" tone={(closed ? c.NO_REPLY : e.pending) ? 'warn' : 'muted'} to={`${base}${closed ? 'never' : 'waiting'}`}
          value={closed ? (c.NO_REPLY ?? 0) : e.pending} sub={c.CLARIFICATION_PENDING ? `${c.CLARIFICATION_PENDING} asked to clarify` : closed ? 'no answer before the deadline' : 'reminders go out automatically'} />
      </div>

      <div className="grid xl:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
        <Card title="Latest replies" icon="chat" action={<Link to={`/events/${e.event_code}/replies`} className="text-[13px] text-accent hover:underline">See all</Link>}>
          {!mail.data ? <Loading /> : mail.data.inbound.length === 0
            ? <Empty icon="chat" title="No replies yet">{e.status === 'ACTIVE' ? 'Replies appear here as guests answer. Each one is read automatically.' : ''}</Empty>
            : <div className="space-y-3">{mail.data.inbound.slice(0, 5).map(i => <ReplyCard key={i.id} i={i} name={i.guest_code ? names[i.guest_code] : undefined} compact onFix={e.status === 'ACTIVE' ? () => onOpen(i.guest_code!) : undefined} />)}</div>}
        </Card>
        <div className="space-y-6">
          {!live && e.status === 'ACTIVE' && <TryReply code={e.event_code} guests={guests} onDone={onChange} />}
          <Card title={`VIPs (${vips.length})`} icon="star">
            {vips.length === 0 ? <p className="text-soft">No VIPs on this list.</p> : (
              <ul className="space-y-1">
                {vips.map(g => (
                  <li key={g.guest_code}>
                    <button onClick={() => onOpen(g.guest_code)} className="w-full flex items-center gap-3 rounded-lg px-2 py-1.5 -mx-2 hover:bg-raise/60 text-left">
                      <Avatar name={g.name} vip />
                      <span className="min-w-0 flex-1 truncate font-medium">{g.name}</span>
                      <Status s={g.status} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <p className="text-[12.5px] text-soft mt-3">VIPs are seated first. A VIP who never replies is flagged to the host at the deadline.</p>
          </Card>
          <Card title="Dietary needs so far" icon="utensils">
            {Object.keys(diet).length === 0 ? <p className="text-soft">None mentioned yet.</p>
              : <div className="flex flex-wrap gap-2">{Object.entries(diet).map(([k, v]) => <span key={k} className="rounded-lg bg-raise px-2.5 py-1.5 text-[13px]"><span className="font-bold">{v}</span> {k}</span>)}</div>}
          </Card>
        </div>
      </div>
    </div>
  )
}

function Ready({ e, live, onChange }: { e: EventSummary; live: boolean; onChange: () => void }) {
  const [confirmLive, setConfirmLive] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function start() {
    setBusy(true); setErr(null)
    try { await api(`/api/events/${e.event_code}/start`, { method: 'POST', body: JSON.stringify({ confirm_live: confirmLive }) }); onChange() }
    catch (x) { setErr((x as Error).message) } finally { setBusy(false) }
  }
  const what = [
    ['send', `Each of the ${e.invited} guests gets one invitation`, 'It asks if they’re coming, whether they bring anyone, and any dietary needs.'],
    ['clock', `Replies are collected for ${e.rsvp_window_minutes} minutes`, `Anyone who hasn’t answered gets a reminder every ${e.reminder_gap_minutes} minutes, two at most.`],
    ['spark', 'Every reply is read for you', 'Unclear answers get one polite clarification email. You can correct any answer.'],
    ['file', 'At the deadline you get the headcount', `VIPs are seated first, then by reply order, up to ${e.venue_capacity} seats. The rest are waitlisted and told.`],
  ]
  return (
    <div className="grid xl:grid-cols-[minmax(0,1fr)_380px] gap-6 items-start rise">
      <Card title="What happens when you start" icon="list">
        <ol className="space-y-4">
          {what.map(([icon, t, d]) => (
            <li key={t} className="flex gap-3">
              <span className="grid place-items-center size-9 rounded-xl bg-accent/14 text-accent shrink-0"><Icon name={icon} size={17} /></span>
              <div><p className="font-semibold">{t}</p><p className="text-soft text-[14px]">{d}</p></div>
            </li>
          ))}
        </ol>
      </Card>
      <section className="card p-5">
        <h2 className="text-[17px] font-bold">Ready to send invitations</h2>
        <p className="text-soft mt-1 mb-4">{live ? 'Live email is on: real emails will go to every guest.' : 'Test mode: invitations are recorded here, not delivered.'}</p>
        {live && <label className="flex items-start gap-2 mb-4 text-[14px]"><input type="checkbox" className="mt-1 size-4 accent-[#e8b75a]" checked={confirmLive} onChange={x => setConfirmLive(x.target.checked)} />I understand {e.invited} real emails will be sent now.</label>}
        <button className="btn btn-accent w-full" disabled={busy || (live && !confirmLive)} onClick={start}><Icon name="send" size={16} />{busy ? 'Starting…' : `Send ${e.invited} invitations`}</button>
        {err && <div className="mt-3"><Notice tone="bad">{err}</Notice></div>}
        {e.upload_warnings.length > 0 && <ul className="mt-4 space-y-1 text-[13px] text-warn">{e.upload_warnings.map(w => <li key={w}>{w}</li>)}</ul>}
        <p className="text-[12.5px] text-soft mt-4">Uploaded {fmt(e.created_at)}{e.source_filename && ` from ${e.source_filename}`}.</p>
      </section>
    </div>
  )
}

