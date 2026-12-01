import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, download, fmt, type EventSummary, type Guest, type Outbound } from '../../api'
import { Avatar, Card, Drawer, Empty, Icon, Loading, Progress, Stat, Status, Tag, ago, human, left, toast, useNow, usePoll } from '../../ui'
import { ReplyCard, ReviewBanner, needsLook, useMail, type Mail } from './shared'

/* ------------------------------------------------------------------ shared filter chips */
function Chips<T extends string>({ items, value, onChange }: { items: { key: T; label: string; n: number; tone?: string }[]; value: T; onChange: (k: T) => void }) {
  return (
    <div className="flex gap-1.5 overflow-x-auto pb-1 -mb-1" role="tablist">
      {items.map(it => (
        <button key={it.key} role="tab" aria-selected={value === it.key} onClick={() => onChange(it.key)}
          className={`shrink-0 inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[13px] font-medium transition-colors ${value === it.key ? 'border-accent bg-accent/15 text-ink' : 'border-line text-soft hover:text-ink'}`}>
          {it.label}<span className={`rounded-full px-1.5 text-[11.5px] ${value === it.key ? 'bg-accent/25' : 'bg-raise'} ${it.tone ?? ''}`}>{it.n}</span>
        </button>
      ))}
    </div>
  )
}

/* ------------------------------------------------------------------ guests */
const FILTERS: Record<string, { label: string; test: (g: Guest) => boolean }> = {
  all: { label: 'Everyone', test: () => true },
  coming: { label: 'Coming', test: g => ['ATTENDING', 'CONFIRMED'].includes(g.status) },
  waiting: { label: 'Waiting for reply', test: g => ['INVITED', 'PENDING'].includes(g.status) },
  clarify: { label: 'Asked to clarify', test: g => g.status === 'CLARIFICATION_PENDING' },
  'not-coming': { label: 'Not coming', test: g => ['DECLINED', 'NOT_ATTENDING'].includes(g.status) },
  waitlisted: { label: 'Waitlisted', test: g => g.status === 'WAITLISTED' },
  never: { label: 'Never replied', test: g => g.status === 'NO_REPLY' },
  vip: { label: 'VIPs', test: g => g.is_vip },
}

export function Guests({ e, guests, onOpen }: { e: EventSummary; guests: Guest[]; onOpen: (gc: string, from?: string[]) => void }) {
  const [params, setParams] = useSearchParams()
  const filter = (params.get('filter') ?? 'all') as keyof typeof FILTERS
  const [q, setQ] = useState('')
  const chips = Object.entries(FILTERS).map(([key, f]) => ({ key, label: f.label, n: guests.filter(f.test).length })).filter(c => c.key === 'all' || c.n > 0 || c.key === filter)
  const rows = useMemo(() => guests.filter(g => (FILTERS[filter] ?? FILTERS.all).test(g) && (!q || `${g.guest_code} ${g.name} ${g.email}`.toLowerCase().includes(q.toLowerCase()))), [guests, filter, q])
  return (
    <div className="rise">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <Chips items={chips} value={filter} onChange={k => setParams(p => { p.set('filter', k); return p })} />
        <label className="relative w-full sm:w-72">
          <Icon name="search" size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-soft" />
          <input className="field !pl-9" placeholder="Search name or email" value={q} onChange={x => setQ(x.target.value)} aria-label="Search guests" />
        </label>
      </div>
      <div className="card overflow-hidden">
        <div className="overflow-x-auto max-h-[70vh]">
          <table className="data">
            <thead><tr><th>Guest</th><th>Answer</th><th className="text-right">Party</th><th className="hidden md:table-cell">Dietary</th><th className="hidden lg:table-cell">Last update</th><th className="w-8" /></tr></thead>
            <tbody>
              {rows.map(g => (
                <tr key={g.guest_code} className="clickable" onClick={() => onOpen(g.guest_code, rows.map(r => r.guest_code))} tabIndex={0} onKeyDown={x => { if (x.key === 'Enter') onOpen(g.guest_code, rows.map(r => r.guest_code)) }}>
                  <td className="min-w-[200px]">
                    <div className="flex items-center gap-3">
                      <Avatar name={g.name} vip={g.is_vip} />
                      <div className="min-w-0"><p className="font-semibold truncate">{g.name}</p><p className="text-[12.5px] text-soft truncate">{g.email}</p></div>
                    </div>
                  </td>
                  <td>
                    <div className="flex flex-wrap gap-1.5"><Status s={g.status} />{g.do_not_contact && <Tag tone="bad">No emails</Tag>}{g.delivery_failed && <Tag tone="bad">Bounced</Tag>}</div>
                  </td>
                  <td className="text-right font-semibold">{['ATTENDING', 'CONFIRMED', 'WAITLISTED'].includes(g.status) ? g.party_size : <span className="text-soft font-normal">—</span>}</td>
                  <td className="hidden md:table-cell">{g.dietary.length ? <div className="flex flex-wrap gap-1">{g.dietary.map(d => <Tag key={d.label} tone="info">{d.label}</Tag>)}</div> : <span className="text-soft">—</span>}</td>
                  <td className="hidden lg:table-cell text-soft whitespace-nowrap text-[13px]">{g.last_reply_at ? `Replied ${ago(g.last_reply_at)}` : g.reminders_sent ? `${g.reminders_sent} reminder${g.reminders_sent > 1 ? 's' : ''} sent` : g.last_email ? 'Invited' : '—'}</td>
                  <td className="text-soft"><Icon name="arrow" size={15} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 && <Empty icon="users" title="No guests here">Try another filter{q && ' or clear the search'}.</Empty>}
        </div>
      </div>
      <p className="text-[13px] text-soft mt-3">Click a guest to see their messages{e.status === 'ACTIVE' ? ' or change their answer' : ''}.</p>
    </div>
  )
}

/* ------------------------------------------------------------------ replies */
export function Replies({ e, guests, mail: data, review, onReview, onOpen }: { e: EventSummary; guests: Guest[]; mail: Mail | null; review: number; onReview: () => void; onOpen: (gc: string) => void }) {
  const mail = { data }
  const [f, setF] = useState<'all' | 'check' | 'other'>('all')
  if (!mail.data) return <Loading />
  const names = Object.fromEntries(guests.map(g => [g.guest_code, g.name]))
  const all = mail.data.inbound
  const check = all.filter(needsLook)
  const other = all.filter(i => i.match_status !== 'MATCHED')
  const rows = f === 'check' ? check : f === 'other' ? other : all
  return (
    <div className="rise">
      {review > 0 && <ReviewBanner n={review} onReview={onReview} />}
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <Chips value={f} onChange={setF} items={[
          { key: 'all', label: 'All replies', n: all.length },
          { key: 'check', label: 'Please check', n: check.length, tone: check.length ? 'text-warn' : '' },
          { key: 'other', label: 'Ignored, late or unknown', n: other.length },
        ]} />
        <p className="text-[13px] text-soft">Every reply is read automatically. If a reading looks wrong, press Fix.</p>
      </div>
      {rows.length === 0 ? <Card><Empty icon="chat" title={f === 'check' ? 'Nothing to check' : 'No replies yet'}>{f === 'check' ? 'Every reply was read clearly.' : ''}</Empty></Card> : (
        <div className="grid lg:grid-cols-2 gap-3">
          {rows.map(i => <ReplyCard key={i.id} i={i} name={i.guest_code ? names[i.guest_code] : undefined} onFix={e.status === 'ACTIVE' ? () => onOpen(i.guest_code!) : undefined} />)}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ emails */
const KIND: Record<string, string> = { INVITATION: 'Invitations', REMINDER: 'Reminders', CLARIFICATION: 'Clarifications', WAITLIST: 'Waitlist notices', ESCALATION: 'VIP alerts', FINAL_REPORT: 'Final report', VALIDATION_FAILURE: 'Upload problems' }
const PROBLEM = ['FAILED', 'UNKNOWN', 'BOUNCED']

export function Emails({ code }: { code: string }) {
  const mail = useMail(code)
  const [kind, setKind] = useState('all')
  const [open, setOpen] = useState<Outbound | null>(null)
  if (!mail.data) return <Loading />
  const out = mail.data.outbound
  const counts = out.reduce<Record<string, number>>((a, o) => ({ ...a, [o.kind]: (a[o.kind] ?? 0) + 1 }), {})
  const problems = out.filter(o => PROBLEM.includes(o.status))
  const rows = kind === 'all' ? out : kind === 'problems' ? problems : out.filter(o => o.kind === kind)
  return (
    <div className="rise">
      <div className="mb-4">
        <Chips value={kind} onChange={setKind} items={[
          { key: 'all', label: 'All emails', n: out.length },
          ...Object.entries(counts).map(([k, n]) => ({ key: k, label: KIND[k] ?? human(k), n })),
          ...(problems.length ? [{ key: 'problems', label: 'Delivery problems', n: problems.length, tone: 'text-bad' }] : []),
        ]} />
      </div>
      <div className="card overflow-hidden">
        <div className="overflow-x-auto max-h-[70vh]">
          <table className="data">
            <thead><tr><th>Email</th><th className="hidden sm:table-cell">To</th><th>Status</th><th className="hidden md:table-cell">When</th></tr></thead>
            <tbody>
              {rows.map(o => (
                <tr key={o.id} className="clickable" onClick={() => setOpen(o)} tabIndex={0} onKeyDown={x => { if (x.key === 'Enter') setOpen(o) }}>
                  <td className="min-w-[200px]"><p className="font-medium">{o.subject}</p><p className="text-[12.5px] text-soft">{KIND[o.kind] ?? human(o.kind)}</p></td>
                  <td className="hidden sm:table-cell text-[13px]">{o.guest_code ?? 'Host'}<div className="text-soft truncate max-w-[220px]">{o.to}</div></td>
                  <td><Status s={o.status} /></td>
                  <td className="hidden md:table-cell text-[13px] text-soft whitespace-nowrap">{fmt(o.sent_at ?? o.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 && <Empty icon="mail" title="No emails yet" />}
        </div>
      </div>
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.subject}>
        {open && (
          <>
            <div className="flex flex-wrap items-center gap-2 mb-1"><Status s={open.status} /><span className="text-[13px] text-soft">to {open.to} · {fmt(open.sent_at ?? open.created_at)}</span></div>
            {open.error && <p className="text-[13px] text-bad mt-2">{open.error}</p>}
            {PROBLEM.includes(open.status) && <button className="btn btn-small mt-3" onClick={() => api(`/api/emails/${open.id}/resend`, { method: 'POST' }).then(() => { mail.reload(); setOpen(null) })}><Icon name="refresh" size={14} />Send again</button>}
            <div className="prose-mail mt-5 rounded-xl bg-ground/60 border border-line p-4">{open.body}</div>
          </>
        )}
      </Drawer>
    </div>
  )
}

/* ------------------------------------------------------------------ final report */
type Report = {
  generated_at: string; body: string; dietary: Record<string, number>; vip_escalations: string[]; totals: Record<string, number>
  rows: { guest_code: string; name: string; is_vip: boolean; status: string; party: number; plus_ones: number; requested_party: number; dietary: { label: string; count: number }[]; reason: string }[]
}

export function Report({ e }: { e: EventSummary }) {
  const now = useNow()
  const { data, error } = usePoll(() => e.status === 'CLOSED' ? api<Report>(`/api/events/${e.event_code}/report`) : Promise.resolve(null), 0, [e.event_code, e.status])
  if (e.status !== 'CLOSED' || error) return (
    <Card>
      <Empty icon="file" title="The final report is made when the RSVP window closes">
        {e.status === 'ACTIVE' ? <>That’s in <span className="text-ink font-semibold">{left(e.closes_at, now).replace(' left', '')}</span> ({fmt(e.closes_at)}). </> : ''}
        It is built from the saved answers and emailed to {e.host_email}. The caterer is never contacted.
      </Empty>
    </Card>
  )
  if (!data) return <Loading />
  const t = data.totals
  const waitlist = data.rows.filter(r => r.status === 'WAITLISTED')
  const label = (s: string) => s === 'ATTENDING' ? 'CONFIRMED' : s
  return (
    <div className="rise space-y-6">
      <div className="grid xl:grid-cols-[360px_minmax(0,1fr)] gap-4">
        <section className="card p-6">
          <p className="text-soft font-medium">Final headcount</p>
          <p className="text-[64px] font-extrabold tracking-[-0.03em] leading-none mt-2 text-ok">{t.total_headcount}</p>
          <p className="text-soft mt-2">people, including {t.additional_attendees} plus-ones</p>
          <Progress value={t.total_headcount} max={t.venue_capacity} tone="ok" className="mt-4" />
          <p className="text-[13px] text-soft mt-2">{t.capacity_utilisation_pct}% of {t.venue_capacity} seats</p>
          <div className="flex flex-wrap gap-2 mt-5">
            <button className="btn btn-small" onClick={() => download(`/api/events/${e.event_code}/report.txt`, `${e.event_code}-final-headcount.txt`)}><Icon name="download" size={14} />Report</button>
            <button className="btn btn-small" onClick={() => download(`/api/events/${e.event_code}/report.csv`, `${e.event_code}-guests.csv`)}><Icon name="download" size={14} />Guest list (CSV)</button>
          </div>
        </section>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
          <Stat label="Seated guests" value={t.attending_guests} icon="check" tone="ok" sub={`+ ${t.additional_attendees} plus-ones`} />
          <Stat label="Not coming" value={t.declined + t.not_attending_unclear} icon="x" tone="muted" sub={`${t.not_attending_unclear} unclear or opted out`} />
          <Stat label="Waitlisted" value={t.waitlisted} icon="clock" tone={t.waitlisted ? 'warn' : 'muted'} sub={`${t.waitlisted_people} people, told by email`} />
          <Stat label="Never replied" value={t.no_reply} icon="alert" tone={t.no_reply ? 'bad' : 'muted'} sub={`${data.vip_escalations.length} VIPs flagged to host`} />
        </div>
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Dietary (seated guests)" icon="utensils">
          {Object.keys(data.dietary).length ? <ul className="space-y-2">{Object.entries(data.dietary).map(([k, v]) => <li key={k} className="flex justify-between"><span>{k}</span><span className="font-bold">{v}</span></li>)}</ul> : <p className="text-soft">None reported.</p>}
        </Card>
        <Card title="VIPs who never replied" icon="star">
          {data.vip_escalations.length ? <ul className="space-y-2">{data.vip_escalations.map(c => <li key={c} className="flex items-center gap-2"><Avatar name={data.rows.find(r => r.guest_code === c)?.name ?? c} vip /><span>{data.rows.find(r => r.guest_code === c)?.name}<span className="block text-[12.5px] text-bad">Not counted · host alerted</span></span></li>)}</ul> : <p className="text-soft">Every VIP replied.</p>}
        </Card>
        <Card title="Waitlist" icon="clock">
          {waitlist.length ? <ul className="space-y-2">{waitlist.map(r => <li key={r.guest_code}>{r.name}<span className="text-soft">, party of {r.requested_party}</span></li>)}</ul> : <p className="text-soft">Nobody was waitlisted.</p>}
        </Card>
      </div>

      <CatererNote e={e} t={t} dietary={data.dietary} />

      <Card title="Every guest" icon="users" pad={false}>
        <div className="overflow-x-auto max-h-[60vh] border-t border-line">
          <table className="data">
            <thead><tr><th>Guest</th><th>Result</th><th className="text-right">Seats</th><th className="hidden md:table-cell">Dietary</th></tr></thead>
            <tbody>{data.rows.map(r => (
              <tr key={r.guest_code}>
                <td><div className="flex items-center gap-3"><Avatar name={r.name} vip={r.is_vip} /><span className="font-medium">{r.name}</span></div></td>
                <td><Status s={label(r.status)} /></td>
                <td className="text-right font-semibold">{r.party || <span className="text-soft font-normal">—</span>}</td>
                <td className="hidden md:table-cell">{r.dietary.length ? r.dietary.map(d => d.label).join(', ') : <span className="text-soft">—</span>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>

      <details className="card p-5 group">
        <summary className="cursor-pointer font-semibold flex items-center gap-2"><Icon name="mail" size={16} className="text-soft" />The email the host received · {fmt(data.generated_at)}</summary>
        <div className="prose-mail mt-4 rounded-xl bg-ground/60 border border-line p-4">{data.body}</div>
      </details>
    </div>
  )
}

/* ------------------------------------------------------------------ activity log */
type Audit = { at: string; actor: string; action: string; guest_code: string | null; detail: Record<string, unknown> }
const WHO: Record<string, string> = { ai: 'Reply reader', host: 'You', system: 'System', worker: 'Scheduler' }

function describe(a: Audit) {
  const d = a.detail
  switch (a.action) {
    case 'state_transition': return `${a.guest_code}: ${human(String(d.from))} → ${human(String(d.to))}. ${d.reason ?? ''}`
    case 'reply_interpreted': return `Read a reply from ${a.guest_code}`
    case 'reminder_queued': return `Reminder ${d.number} to ${a.guest_code}`
    case 'answer_set_by_host': return `Answer for ${a.guest_code} changed by hand`
    case 'event_started': return `Invitations queued (${d.invitations})`
    case 'event_created': return `Guest list uploaded (${d.guests} guests)`
    case 'event_closed': return `RSVP closed, headcount ${d.headcount}`
    case 'vip_escalated': return `VIP ${a.guest_code} never replied, host alerted`
    default: return `${human(a.action)}${a.guest_code ? ` · ${a.guest_code}` : ''}`
  }
}

export function Activity({ code }: { code: string }) {
  const { data } = usePoll(() => api<Audit[]>(`/api/events/${code}/audit`), 5000, [code])
  const [all, setAll] = useState(false)
  if (!data) return <Loading />
  const rows = all ? data : data.filter(a => a.action !== 'reply_interpreted')
  return (
    <div className="rise">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <p className="text-soft">Every change, who made it and why. Kept for audit.</p>
        <label className="flex items-center gap-2 text-[13px] text-soft"><input type="checkbox" className="accent-[#e8b75a]" checked={all} onChange={x => setAll(x.target.checked)} />Show every technical step</label>
      </div>
      <Card pad={false}>
        {rows.length === 0 ? <Empty title="No activity yet" /> : (
          <ol className="divide-y divide-line">
            {rows.map((a, i) => (
              <li key={i} className="flex gap-4 px-5 py-3">
                <span className="text-[12.5px] text-soft w-28 shrink-0 pt-0.5">{fmt(a.at)}</span>
                <span className="min-w-0 flex-1">{describe(a)}</span>
                <span className="hidden sm:inline text-[12.5px] text-soft shrink-0">{WHO[a.actor] ?? a.actor}</span>
              </li>
            ))}
          </ol>
        )}
      </Card>
    </div>
  )
}

/** A plain-text summary the host can paste into their own email to the caterer. We never email the caterer. */
function CatererNote({ e, t, dietary }: { e: EventSummary; t: Record<string, number>; dietary: Record<string, number> }) {
  const diet = Object.entries(dietary)
  const text = [
    `Final headcount for ${e.name} (${e.event_code})`,
    '',
    `Please plan for ${t.total_headcount} guests (${t.attending_guests} invited guests plus ${t.additional_attendees} companions).`,
    '',
    'Dietary requirements:',
    ...(diet.length ? diet.map(([k, v]) => `- ${k}: ${v}`) : ['- None reported']),
    '',
    `Everyone else needs the standard menu (${t.total_headcount - diet.reduce((a, [, v]) => a + v, 0)} guests).`,
    '',
    'Thank you,',
    'Basil & Brass Events',
  ].join('\n')
  async function copy() {
    try { await navigator.clipboard.writeText(text); toast({ title: 'Copied for your caterer', text: 'Paste it into your own email or message.', tone: 'ok', icon: 'copy' }) }
    catch { toast({ title: 'Could not copy automatically', text: 'Select the text and copy it by hand.', tone: 'warn', icon: 'alert' }) }
  }
  return (
    <Card title="For your caterer" icon="utensils" action={<button className="btn btn-accent btn-small" onClick={copy}><Icon name="copy" size={14} />Copy summary</button>}>
      <p className="text-[13px] text-soft mb-3">Ready to paste into your own email. Basil & Brass never contacts the caterer itself.</p>
      <pre className="prose-mail rounded-xl bg-ground/60 border border-line p-4 select-all font-sans">{text}</pre>
    </Card>
  )
}
