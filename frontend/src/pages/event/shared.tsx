import { useEffect, useState } from 'react'
import { api, fmt, type EventSummary, type Guest, type Inbound, type Outbound } from '../../api'
import { Avatar, Drawer, Icon, Notice, Status, Tag, ago, toast, usePoll } from '../../ui'

export type Mail = { outbound: Outbound[]; inbound: Inbound[] }
export const useMail = (code: string, ms = 4000) => usePoll(() => api<Mail>(`/api/events/${code}/emails`), ms, [code])

export const DIETARY = ['Vegetarian', 'Vegan', 'Jain', 'Eggless', 'Pescatarian', 'Halal', 'Kosher', 'Gluten-free', 'Dairy-free', 'Nut allergy', 'Shellfish allergy', 'Diabetic']

type Reading = { attendance?: string; plus_ones?: number | null; dietary?: { label: string; count: number }[]; do_not_contact?: boolean; needs_clarification?: boolean; confidence?: number }

/** Did the reader find this reply hard? Then the host should glance at it. */
export const needsLook = (i: Inbound) => {
  const r = i.interpretation as Reading | null
  return i.match_status === 'MATCHED' && !!r && (!!r.needs_clarification || Number(r.confidence) < 0.8)
}

/** The machine's reading of a reply, in a sentence a person would say. */
export function Understood({ i }: { i: Inbound }) {
  const r = i.interpretation as Reading | null
  if (!r) return null
  const att = r.attendance === 'ATTENDING' ? (r.plus_ones ? `Coming with ${r.plus_ones} guest${r.plus_ones > 1 ? 's' : ''}` : 'Coming')
    : r.attendance === 'NOT_ATTENDING' ? 'Not coming' : r.attendance === 'UNSURE' ? 'Not sure yet' : 'Didn’t say if coming'
  const tone = r.attendance === 'ATTENDING' ? 'ok' : r.attendance === 'NOT_ATTENDING' ? 'muted' : 'warn'
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[12.5px] text-soft mr-0.5 inline-flex items-center gap-1"><Icon name="spark" size={13} className="text-info" />Understood as</span>
      <Tag tone={tone}>{att}</Tag>
      {(r.dietary ?? []).map(d => <Tag key={d.label} tone="info">{d.label}{d.count > 1 ? ` ×${d.count}` : ''}</Tag>)}
      {r.do_not_contact && <Tag tone="bad">Don’t email again</Tag>}
      {needsLook(i) && <Tag tone="warn"><Icon name="alert" size={12} />Please check</Tag>}
    </div>
  )
}

const plain = (d: string) => d
  .replace(/^ATTENDING, party of (\d+)/, (_, n) => `Marked as coming, party of ${n}`)
  .replace(/^DECLINED - no further RSVP emails/, 'Marked as not coming. No more RSVP emails.')
  .replace(/^Unclear - the one clarification email was sent/, 'Unclear, so one clarification email was sent')
  .replace(/^Update to existing RSVP: /, 'Updated their RSVP: ')

export function ReplyCard({ i, name, onFix, compact = false }: { i: Inbound; name?: string; onFix?: () => void; compact?: boolean }) {
  return (
    <article className={`rounded-xl border ${needsLook(i) ? 'border-warn/35 bg-warn/[0.04]' : 'border-line bg-raise/40'} p-4`}>
      <div className="flex items-center gap-3">
        <Avatar name={name ?? i.from} />
        <div className="min-w-0 flex-1">
          <p className="font-semibold truncate">{name ?? i.from}</p>
          <p className="text-[12.5px] text-soft truncate">{i.guest_code ?? i.from} · {ago(i.received_at)}{i.source === 'simulated' && ' · test reply'}</p>
        </div>
        {i.match_status !== 'MATCHED' && <Status s={i.match_status} />}
        {onFix && i.guest_code && <button className="btn btn-small" onClick={onFix}><Icon name="edit" size={14} />Fix</button>}
      </div>
      <p className={`mt-3 ${compact ? 'line-clamp-2' : ''} text-[15px] leading-relaxed`}>“{i.reply_text || '(empty message)'}”</p>
      <div className="mt-3"><Understood i={i} /></div>
      {i.decision && !compact && <p className="mt-2 text-[13px] text-soft">{plain(i.decision)}</p>}
    </article>
  )
}

const EXAMPLES = ['Yes, I’ll be there!', 'Coming with my wife, she is vegetarian', 'We are 4 of us, one Jain', 'Maybe, I’ll confirm later', 'Sorry, can’t make it', 'Please stop emailing me']

/** Test mode only: type what a guest would write back; it runs through the real pipeline. */
export function TryReply({ code, guests, onDone }: { code: string; guests: Guest[]; onDone: () => void }) {
  const [guest, setGuest] = useState('')
  const [text, setText] = useState('')
  const [res, setRes] = useState<{ decision: string | null; interpretation: Record<string, unknown> | null; match_status: string; interpreter: string | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  async function send() {
    setBusy(true); setErr(null); setRes(null)
    try {
      setRes(await api(`/api/events/${code}/simulate-reply`, { method: 'POST', body: JSON.stringify({ guest_code: guest, body: text }) }))
      setText(''); onDone()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <section className="card p-5">
      <h2 className="flex items-center gap-2 text-[15px] font-semibold"><Icon name="chat" size={17} className="text-soft" />Try a guest reply</h2>
      <p className="text-[13px] text-soft mt-1 mb-4">Test mode: write what a guest might reply. It is read and applied exactly like a real email.</p>
      <select className="field mb-2" value={guest} onChange={e => setGuest(e.target.value)} aria-label="Guest">
        <option value="">Choose a guest…</option>
        {guests.map(g => <option key={g.guest_code} value={g.guest_code}>{g.name}{g.is_vip ? ' ★' : ''}</option>)}
      </select>
      <textarea className="field mb-2" rows={3} value={text} onChange={e => setText(e.target.value)} placeholder="Their reply, in their own words" aria-label="Reply text" />
      <div className="flex flex-wrap gap-1.5 mb-3">{EXAMPLES.map(x => <button key={x} type="button" className="rounded-full border border-line px-2.5 py-1 text-[12px] text-soft hover:text-ink hover:border-accent/50 transition-colors" onClick={() => setText(x)}>{x}</button>)}</div>
      <button className="btn btn-accent w-full" disabled={busy || !guest || !text.trim()} onClick={send}><Icon name="send" size={15} />{busy ? 'Reading…' : 'Send test reply'}</button>
      {err && <div className="mt-3"><Notice tone="bad">{err}</Notice></div>}
      {res && (
        <div className="mt-4 rounded-xl bg-raise/60 p-3 fade">
          <Understood i={{ interpretation: res.interpretation, match_status: res.match_status } as Inbound} />
          {res.decision && <p className="mt-2 text-[13px]">{plain(res.decision)}</p>}
        </div>
      )}
    </section>
  )
}

/** Everything about one guest, and the one place to correct their answer. */
export type Nav = { index: number; total: number; prev?: () => void; next?: () => void }

export function GuestDrawer({ code, ev, guest, nav, onClose, onChange }: { code: string; ev: EventSummary; guest: Guest | undefined; nav?: Nav; onClose: () => void; onChange: () => void }) {
  const mail = useMail(code, guest ? 4000 : 0)
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.closest?.('input, textarea, select')) return  // typing, not navigating
      if (e.key === 'ArrowLeft' && nav?.prev) nav.prev()
      if (e.key === 'ArrowRight' && nav?.next) nav.next()
    }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [nav])
  if (!guest) return null
  const g = guest
  const timeline = [
    ...(mail.data?.inbound ?? []).filter(i => i.guest_code === g.guest_code).map(i => ({ at: i.received_at, in: i as Inbound | null, out: null as Outbound | null })),
    ...(mail.data?.outbound ?? []).filter(o => o.guest_code === g.guest_code).map(o => ({ at: o.sent_at ?? o.created_at, in: null, out: o })),
  ].sort((a, b) => b.at.localeCompare(a.at))
  return (
    <Drawer open onClose={onClose} title={
      <span className="flex items-center gap-3">
        <Avatar name={g.name} vip={g.is_vip} />
        <span className="min-w-0 flex-1"><span className="block truncate">{g.name}</span><span className="block text-[12.5px] text-soft font-normal truncate">{g.email}</span></span>
        {nav && nav.total > 1 && (
          <span className="flex items-center gap-1 shrink-0 text-[12.5px] text-soft font-normal">
            <button className="btn btn-small !px-2" disabled={!nav.prev} onClick={nav.prev} aria-label="Previous guest" title="Previous (left arrow)"><Icon name="back" size={14} /></button>
            <span className="w-14 text-center">{nav.index + 1} of {nav.total}</span>
            <button className="btn btn-small !px-2" disabled={!nav.next} onClick={nav.next} aria-label="Next guest" title="Next (right arrow)"><Icon name="arrow" size={14} /></button>
          </span>
        )}
      </span>}>
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <Status s={g.status} />
        {g.is_vip && <Tag tone="warn"><Icon name="star" size={12} />VIP, seated first</Tag>}
        {g.do_not_contact && <Tag tone="bad">Asked not to be emailed</Tag>}
        {g.delivery_failed && <Tag tone="bad">Email delivery failed</Tag>}
      </div>
      {g.status_reason && <p className="text-soft mb-5">{g.status_reason}</p>}
      <dl className="grid grid-cols-3 gap-2 mb-6">
        <Fact k="Party" v={['ATTENDING', 'CONFIRMED', 'WAITLISTED'].includes(g.status) ? `${g.party_size}` : '—'} />
        <Fact k="Reminders" v={`${g.reminders_sent} of 2`} />
        <Fact k="Dietary" v={g.dietary.length ? g.dietary.map(d => d.label).join(', ') : 'None'} />
      </dl>

      {['DRAFT', 'ACTIVE'].includes(ev.status) && <EmailFix key={`${g.guest_code}-${g.delivery_failed}`} code={code} g={g} onDone={() => { onChange(); mail.reload() }} />}
      {ev.status === 'ACTIVE' && <AnswerForm key={g.guest_code} code={code} g={g} onSaved={() => { onChange(); mail.reload() }} />}
      {ev.status === 'CLOSED' && <Notice tone="muted" icon="clock">The RSVP window is closed, so this answer is final.</Notice>}

      <h3 className="font-semibold mt-7 mb-3">Messages</h3>
      {timeline.length === 0 && <p className="text-soft">No emails yet.</p>}
      <ol className="space-y-3">
        {timeline.map((t, k) => t.in ? (
          <li key={k}><ReplyCard i={t.in} name={g.name} /></li>
        ) : (
          <li key={k} className="flex gap-3 items-start rounded-xl border border-line p-3">
            <span className="grid place-items-center size-8 rounded-lg bg-raise text-soft shrink-0"><Icon name="mail" size={15} /></span>
            <div className="min-w-0 flex-1">
              <p className="text-[14px] font-medium">{t.out!.subject}</p>
              <p className="text-[12.5px] text-soft">We sent · {fmt(t.at)}</p>
            </div>
            <Status s={t.out!.status} />
          </li>
        ))}
      </ol>
    </Drawer>
  )
}

function Fact({ k, v }: { k: string; v: string }) {
  return <div className="rounded-xl bg-raise/60 px-3 py-2.5 min-w-0"><dt className="text-[12px] text-soft">{k}</dt><dd className="font-semibold truncate" title={v}>{v}</dd></div>
}

type Start = { coming: boolean | null; plus: number; diet: string[] }
function AnswerForm({ code, g, onSaved, start, title = 'Change answer', hint = 'Use this if a reply was misread, or the guest told you by phone.' }: { code: string; g: Guest; onSaved: () => void; start?: Start; title?: string; hint?: string }) {
  const [coming, setComing] = useState<boolean | null>(start ? start.coming : ['ATTENDING'].includes(g.status) ? true : ['DECLINED', 'NOT_ATTENDING'].includes(g.status) ? false : null)
  const [plus, setPlus] = useState(start ? start.plus : g.plus_ones)
  const [diet, setDiet] = useState<string[]>(start ? start.diet : g.dietary.map(d => d.label).filter(l => DIETARY.includes(l)))
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  async function save() {
    setBusy(true); setMsg(null)
    try {
      await api(`/api/events/${code}/guests/${g.guest_code}/answer`, { method: 'POST', body: JSON.stringify({ attending: coming, plus_ones: coming ? plus : 0, dietary: coming ? diet : [] }) })
      setMsg({ ok: true, text: 'Saved. The guest is not emailed about this change.' })
      toast({ title: `Saved: ${g.name}`, text: coming ? `Coming, party of ${1 + plus}` : 'Not coming', tone: 'ok', icon: 'check',
        action: { label: 'Undo', run: async () => {
          try {
            await api(`/api/events/${code}/guests/${g.guest_code}/answer/undo`, { method: 'POST' })
            toast({ title: 'Change undone', text: `${g.name} is back as before`, tone: 'muted', icon: 'refresh' }); onSaved()
          } catch (x) { toast({ title: 'Could not undo', text: (x as Error).message, tone: 'bad', icon: 'alert' }) }
        } } })
      onSaved()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  const seg = (v: boolean, l: string) => <button type="button" onClick={() => setComing(v)} className={`flex-1 rounded-lg py-2 text-[14px] font-semibold transition-colors ${coming === v ? (v ? 'bg-ok/20 text-ok' : 'bg-raise-2 text-ink') : 'text-soft hover:text-ink'}`} aria-pressed={coming === v}>{l}</button>
  return (
    <section className="rounded-2xl border border-line bg-raise/40 p-4">
      <h3 className="font-semibold flex items-center gap-2"><Icon name="edit" size={16} />{title}</h3>
      <p className="text-[13px] text-soft mt-0.5 mb-3">{hint}</p>
      <div className="flex gap-1 rounded-xl bg-ground/60 p-1 mb-3">{seg(true, 'Coming')}{seg(false, 'Not coming')}</div>
      {coming && (
        <div className="fade space-y-3">
          <div className="flex items-center justify-between gap-3">
            <span className="text-[14px]">Extra guests they’re bringing</span>
            <div className="flex items-center gap-1">
              <button type="button" className="btn btn-small w-8" onClick={() => setPlus(p => Math.max(0, p - 1))} aria-label="One fewer">−</button>
              <span className="w-8 text-center font-bold" aria-live="polite">{plus}</span>
              <button type="button" className="btn btn-small w-8" onClick={() => setPlus(p => Math.min(10, p + 1))} aria-label="One more">+</button>
            </div>
          </div>
          <div>
            <span className="text-[14px]">Dietary needs</span>
            <div className="flex flex-wrap gap-1.5 mt-2">
              {DIETARY.map(d => {
                const on = diet.includes(d)
                return <button type="button" key={d} aria-pressed={on} onClick={() => setDiet(x => on ? x.filter(y => y !== d) : [...x, d])} className={`rounded-full border px-2.5 py-1 text-[12.5px] transition-colors ${on ? 'border-info/60 bg-info/15 text-ink' : 'border-line text-soft hover:text-ink'}`}>{d}</button>
              })}
            </div>
          </div>
        </div>
      )}
      <button className="btn btn-accent w-full mt-4" disabled={busy || coming === null} onClick={save}>{busy ? 'Saving…' : coming === null ? 'Choose Coming or Not coming' : coming ? `Save: coming, party of ${1 + plus}` : 'Save: not coming'}</button>
      {msg && <p className={`mt-2 text-[13px] ${msg.ok ? 'text-ok' : 'text-bad'}`}>{msg.text}</p>}
    </section>
  )
}

/** Replies the reader wasn't sure about, whose guest hasn't been settled since (by a later reply or by you). */
export function toReview(ev: EventSummary, guests: Guest[], inbound: Inbound[]) {
  if (ev.status !== 'ACTIVE') return []
  const latest = new Map<string, Inbound>()
  for (const i of inbound) if (i.match_status === 'MATCHED' && i.guest_code && !latest.has(i.guest_code)) latest.set(i.guest_code, i)  // inbound is newest first
  return guests.filter(g => {
    const i = latest.get(g.guest_code)
    return i && needsLook(i) && !(g.status_reason ?? '').startsWith('Set by you')
  }).map(g => ({ g, i: latest.get(g.guest_code)! }))
}

/** Walk through every uncertain reply, one at a time: confirm or correct it, or skip. */
export function ReviewQueue({ code, ev, guests, inbound, onClose, onChange }: { code: string; ev: EventSummary; guests: Guest[]; inbound: Inbound[]; onClose: () => void; onChange: () => void }) {
  const [skipped, setSkipped] = useState<string[]>([])
  const [done, setDone] = useState<string[]>([])
  const queue = toReview(ev, guests, inbound).filter(x => !skipped.includes(x.g.guest_code) && !done.includes(x.g.guest_code))
  const cur = queue[0]
  const handled = done.length + skipped.length
  const r = cur?.i.interpretation as { attendance?: string; plus_ones?: number | null; dietary?: { label: string }[] } | null
  return (
    <Drawer open onClose={onClose} title={<span>Check replies <span className="text-soft font-normal text-[14px]">· {cur ? `${handled + 1} of ${handled + queue.length}` : 'done'}</span></span>}>
      {!cur ? (
        <div className="text-center py-10">
          <span className="grid place-items-center size-14 rounded-2xl bg-ok/15 text-ok mx-auto mb-3"><Icon name="check" size={26} /></span>
          <p className="font-semibold text-[17px]">All caught up</p>
          <p className="text-soft mt-1">{done.length} confirmed{skipped.length ? `, ${skipped.length} skipped for now` : ''}.</p>
          <button className="btn btn-accent mt-5" onClick={onClose}>Done</button>
        </div>
      ) : (
        <div key={cur.g.guest_code} className="fade space-y-4">
          <div className="h-1.5 rounded-full bg-raise overflow-hidden"><div className="bar h-full bg-accent rounded-full" style={{ width: `${(100 * handled) / (handled + queue.length)}%` }} /></div>
          <ReplyCard i={cur.i} name={cur.g.name} />
          <AnswerForm code={code} g={cur.g} title="What did they mean?" hint="Filled in from their reply. Adjust if needed, then save."
            start={{ coming: r?.attendance === 'ATTENDING' ? true : r?.attendance === 'NOT_ATTENDING' ? false : null, plus: r?.plus_ones ?? 0,
              diet: (r?.dietary ?? []).map(d => d.label).filter(l => DIETARY.includes(l)) }}
            onSaved={() => { setDone(d => [...d, cur.g.guest_code]); onChange() }} />
          <button className="btn btn-ghost w-full" onClick={() => setSkipped(x => [...x, cur.g.guest_code])}>Skip for now and wait for their reply</button>
        </div>
      )}
    </Drawer>
  )
}

export function ReviewBanner({ n, onReview }: { n: number; onReview: () => void }) {
  return (
    <div className="pop mb-5 flex flex-wrap items-center gap-3 rounded-2xl border border-accent/40 bg-gradient-to-r from-accent/18 to-accent/5 px-4 py-3">
      <span className="grid place-items-center size-9 rounded-xl bg-accent/20 text-accent"><Icon name="spark" size={18} /></span>
      <p className="flex-1 min-w-[200px]"><span className="font-semibold">{n} repl{n > 1 ? 'ies need' : 'y needs'} a quick check.</span> <span className="text-soft">The reader wasn’t sure what {n > 1 ? 'they' : 'it'} meant.</span></p>
      <button className="btn btn-accent" onClick={onReview}><Icon name="check" size={16} />Review now</button>
    </div>
  )
}

/** Correct a guest's address; a failed invitation goes out again to the new one. */
function EmailFix({ code, g, onDone }: { code: string; g: Guest; onDone: () => void }) {
  const failed = g.delivery_failed
  const [open, setOpen] = useState(failed)
  const [v, setV] = useState(g.email)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  async function save() {
    setBusy(true); setErr(null)
    try {
      const r = await api<{ resent: boolean; guest: Guest }>(`/api/events/${code}/guests/${g.guest_code}/email`, { method: 'POST', body: JSON.stringify({ email: v }) })
      toast({ title: 'Email address updated', text: r.resent ? `Invitation sent again to ${r.guest.email}` : `Future emails go to ${r.guest.email}`, tone: 'ok', icon: 'mail' })
      setOpen(false); onDone()
    } catch (x) { setErr((x as Error).message) } finally { setBusy(false) }
  }
  if (!open) return <button className="mb-5 inline-flex items-center gap-1.5 text-[13px] text-soft hover:text-ink" onClick={() => setOpen(true)}><Icon name="edit" size={13} />Edit email address</button>
  return (
    <section className={`rounded-2xl border p-4 mb-5 ${failed ? 'border-bad/40 bg-bad/8' : 'border-line bg-raise/40'}`}>
      <h3 className={`font-semibold flex items-center gap-2 ${failed ? 'text-bad' : ''}`}><Icon name={failed ? 'alert' : 'mail'} size={16} />{failed ? 'The invitation could not be delivered' : 'Email address'}</h3>
      <p className="text-[13px] text-soft mt-0.5 mb-3">{failed ? 'Check the address with the guest or host and correct it. The invitation goes out again straight away.' : 'Correct a typo here. If an invitation failed, it is sent again.'}</p>
      <div className="flex flex-col sm:flex-row gap-2">
        <input className="field" type="email" value={v} onChange={x => setV(x.target.value)} aria-label="Email address" onKeyDown={x => { if (x.key === 'Enter') save() }} />
        <button className="btn btn-accent shrink-0" disabled={busy || !v.trim() || v.trim().toLowerCase() === g.email} onClick={save}>{busy ? 'Saving…' : failed ? 'Save and resend' : 'Save'}</button>
      </div>
      {err && <p className="text-[13px] text-bad mt-2">{err}</p>}
      {!failed && <button className="mt-2 text-[12.5px] text-soft hover:text-ink" onClick={() => { setOpen(false); setV(g.email); setErr(null) }}>Cancel</button>}
    </section>
  )
}
