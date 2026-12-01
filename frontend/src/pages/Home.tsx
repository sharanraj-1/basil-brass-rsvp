import { Link } from 'react-router-dom'
import { api, fmt, type EventSummary } from '../api'
import { Card, Empty, Icon, Loading, Notice, Progress, Stat, Status, ago, left, useNow, usePoll } from '../ui'

type Dash = {
  totals: { events: number; active: number; draft: number; completed: number; guests: number; confirmed: number; attending_open: number; pending: number; waitlisted: number; needs_attention: number }
  events: EventSummary[]
  recent: { at: string; action: string; event_code: string; guest_code: string | null }[]
  unmatched_inbound: number
}

const ACTION: Record<string, [string, string, string]> = {
  event_created: ['upload', 'text-soft', 'Guest list uploaded'],
  event_started: ['send', 'text-accent', 'Invitations sent'],
  reply_interpreted: ['chat', 'text-ok', 'Reply received'],
  reminder_queued: ['clock', 'text-warn', 'Reminder sent'],
  vip_escalated: ['star', 'text-bad', 'VIP never replied, host told'],
  event_closed: ['file', 'text-ok', 'RSVP closed, headcount sent'],
  do_not_contact: ['x', 'text-soft', 'Asked not to be emailed'],
  email_failed: ['alert', 'text-bad', 'Email could not be delivered'],
}

export function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

export default function Home() {
  const { data, error } = usePoll(() => api<Dash>('/api/dashboard'), 5000)
  const now = useNow()
  if (error) return <Notice tone="bad" icon="alert">Could not load your events: {error}</Notice>
  if (!data) return <Loading />
  const t = data.totals
  const names = Object.fromEntries(data.events.map(e => [e.event_code, e.name]))
  const attention = data.events.filter(e => e.attention.length && e.status !== 'CLOSED')  // closed events are history, not tasks
  const open = data.events.filter(e => e.status === 'ACTIVE')

  return (
    <div className="rise">
      <section className="hero px-6 py-7 sm:px-8 sm:py-8 mb-6">
        <div className="relative z-10 flex flex-wrap items-center justify-between gap-6">
          <div className="min-w-0">
            <p className="text-[13px] text-soft">{new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}</p>
            <h1 className="brand text-[32px] sm:text-[40px] font-semibold leading-tight mt-1">{greeting()}<span className="text-brass">.</span></h1>
            <p className="text-[15px] mt-1.5 text-ink/85">{
              t.events === 0 ? 'Let’s set up your first event.'
                : `${t.active ? `${t.active} event${t.active > 1 ? 's are' : ' is'} collecting replies` : 'No event is collecting replies right now'}${attention.length ? ` · ${attention.length} need${attention.length > 1 ? '' : 's'} you` : ' · nothing needs you'}.`
            }</p>
            <Link to="/new" className="btn btn-accent mt-5"><Icon name="plus" size={16} />New event</Link>
          </div>
          <img src="/logo.svg" alt="" width={124} height={124} className="hidden sm:block logo-sway opacity-95 drop-shadow-[0_18px_40px_rgba(232,183,90,.3)]" />
        </div>
      </section>

      {t.events === 0 ? <FirstRun /> : (
        <>
          {(attention.length > 0 || data.unmatched_inbound > 0) && (
            <Card title="Needs you" icon="alert" className="mb-6 !border-bad/30">
              <ul className="divide-y divide-line">
                {attention.map(e => (
                  <li key={e.event_code} className="flex flex-wrap items-center gap-3 py-3 first:pt-0 last:pb-0">
                    <span className="grid place-items-center size-9 rounded-xl bg-bad/12 text-bad"><Icon name="alert" size={17} /></span>
                    <div className="min-w-0 flex-1"><p className="font-semibold">{e.name}</p><p className="text-sm text-soft">{e.attention.join(' · ')}</p></div>
                    <Link to={`/events/${e.event_code}`} className="btn btn-small">Review<Icon name="arrow" size={14} /></Link>
                  </li>
                ))}
                {data.unmatched_inbound > 0 && (
                  <li className="flex items-center gap-3 py-3 last:pb-0">
                    <span className="grid place-items-center size-9 rounded-xl bg-warn/12 text-warn"><Icon name="mail" size={17} /></span>
                    <p className="flex-1">{data.unmatched_inbound} email{data.unmatched_inbound > 1 ? 's' : ''} came from someone not on any guest list. Nothing was changed.</p>
                  </li>
                )}
              </ul>
            </Card>
          )}

          <div className="grid grid-cols-2 xl:grid-cols-4 gap-3 sm:gap-4 mb-6">
            <Stat label="Collecting replies" value={t.active} icon="clock" tone="accent" sub={`${t.draft} not started · ${t.completed} closed`} />
            <Stat label="Seats requested" value={t.attending_open} icon="users" tone="ok" sub="on events still open" />
            <Stat label="Waiting for reply" value={t.pending} icon="chat" tone={t.pending ? 'warn' : 'muted'} sub="no clear answer yet" />
            <Stat label="Seats confirmed" value={t.confirmed} icon="check" tone="info" sub="in final headcounts" />
          </div>

          <div className="grid xl:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start">
            <section>
              <h2 className="text-[15px] font-semibold mb-3">Your events</h2>
              <div className="grid md:grid-cols-2 gap-4">
                {[...open, ...data.events.filter(e => e.status !== 'ACTIVE')].map(e => <EventCard key={e.event_code} e={e} now={now} />)}
              </div>
            </section>
            <Card title="Latest activity" icon="refresh" pad={false}>
              {data.recent.length === 0 ? <Empty title="Nothing yet" icon="list" /> : (
                <ul className="px-5 pb-4">
                  {data.recent.map((a, i) => {
                    const [icon, color, text] = ACTION[a.action] ?? ['list', 'text-soft', a.action]
                    return (
                      <li key={i}>
                        <Link to={`/events/${a.event_code}`} className="flex gap-3 py-2.5 rounded-lg hover:bg-raise/60 -mx-2 px-2">
                          <span className={`grid place-items-center size-8 shrink-0 rounded-lg bg-raise ${color}`}><Icon name={icon} size={15} /></span>
                          <span className="min-w-0 flex-1">
                            <span className="block text-[14px] font-medium">{text}{a.guest_code && <span className="text-soft font-normal"> · {a.guest_code}</span>}</span>
                            <span className="block text-[12.5px] text-soft truncate">{names[a.event_code] ?? a.event_code} · {ago(a.at)}</span>
                          </span>
                        </Link>
                      </li>
                    )
                  })}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

function EventCard({ e, now }: { e: EventSummary; now: number }) {
  const c = e.counts
  const closed = e.status === 'CLOSED'
  const seats = closed ? e.confirmed_headcount : e.requested_seats
  const coming = closed ? (c.CONFIRMED ?? 0) : (c.ATTENDING ?? 0)
  const notComing = (c.DECLINED ?? 0) + (c.NOT_ATTENDING ?? 0)
  const waiting = closed ? (c.NO_REPLY ?? 0) : e.pending
  const over = !closed && seats > e.venue_capacity
  return (
    <Link to={`/events/${e.event_code}`} className="card card-hover p-5 block">
      <div className="flex items-center justify-between gap-2 mb-3">
        <Status s={e.status} />
        <span className="text-[12.5px] text-soft">{e.status === 'ACTIVE' ? left(e.closes_at, now) : closed ? `Closed ${fmt(e.closed_at)}` : 'Draft'}</span>
      </div>
      <h3 className="font-bold text-[17px] leading-snug">{e.name}</h3>
      <p className="text-[13px] text-soft">{e.event_code} · {e.invited} guests invited</p>

      {e.status === 'DRAFT' ? (
        <p className="mt-4 text-sm text-soft">Ready to send invitations for {e.venue_capacity} seats.</p>
      ) : (
        <>
          <div className="flex items-baseline justify-between mt-4 mb-1.5">
            <span className="text-sm"><span className="text-[20px] font-bold">{seats}</span><span className="text-soft"> / {e.venue_capacity} seats {closed ? 'confirmed' : 'requested'}</span></span>
            {over && <span className="text-[12.5px] text-warn font-semibold">Over by {seats - e.venue_capacity}</span>}
          </div>
          <Progress value={seats} max={e.venue_capacity} tone={over ? 'warn' : closed ? 'ok' : 'accent'} />
          <div className="grid grid-cols-3 gap-2 mt-4 text-center">
            <Mini n={coming} label="Coming" tone="text-ok" />
            <Mini n={notComing} label="Not coming" tone="text-soft" />
            <Mini n={waiting} label={closed ? 'Never replied' : 'Waiting'} tone={waiting ? 'text-warn' : 'text-soft'} />
          </div>
        </>
      )}
      {e.attention.length > 0 && <p className="mt-4 flex items-center gap-1.5 text-[13px] text-bad"><Icon name="alert" size={14} />{e.attention[0]}{e.attention.length > 1 && ` +${e.attention.length - 1} more`}</p>}
    </Link>
  )
}

function Mini({ n, label: l, tone }: { n: number; label: string; tone: string }) {
  return <div className="rounded-lg bg-raise/70 py-2"><div className={`text-[17px] font-bold ${tone}`}>{n}</div><div className="text-[12px] text-soft">{l}</div></div>
}

function FirstRun() {
  const steps = [
    ['upload', 'Upload your guest list', 'One Excel file with the guests and the event details. Every row is checked first.'],
    ['send', 'We invite and follow up', 'Invitations go out, replies are read automatically, and people who haven’t answered get up to two reminders.'],
    ['file', 'You get the final headcount', 'When the RSVP window closes, VIPs are seated first and the host gets the headcount and dietary list.'],
  ]
  return (
    <Card>
      <div className="grid md:grid-cols-3 gap-6 py-4">
        {steps.map(([icon, title, text], i) => (
          <div key={title}>
            <span className="grid place-items-center size-11 rounded-2xl bg-accent/14 text-accent mb-3"><Icon name={icon} size={20} /></span>
            <p className="font-semibold">{i + 1}. {title}</p>
            <p className="text-soft mt-1">{text}</p>
          </div>
        ))}
      </div>
      <Link to="/new" className="btn btn-accent mt-2"><Icon name="upload" size={16} />Upload a guest list</Link>
    </Card>
  )
}
