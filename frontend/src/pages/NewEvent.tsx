import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type EventSummary, type Health, type Validation } from '../api'
import { Avatar, Card, Icon, Notice, PageHeader, Stat, Tag } from '../ui'

export default function NewEvent({ health }: { health: Health | null }) {
  const [file, setFile] = useState<File | null>(null)
  const [result, setResult] = useState<Validation | null>(null)
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const navigate = useNavigate()

  async function check(f: File) {
    setFile(f); setResult(null); setError(null); setBusy(true)
    const fd = new FormData(); fd.append('file', f)
    try { setResult(await api<Validation>('/api/uploads/validate', { method: 'POST', body: fd })) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function create() {
    if (!file) return
    setBusy(true); setError(null)
    const fd = new FormData(); fd.append('file', file)
    try {
      const ev = await api<EventSummary>('/api/events', { method: 'POST', body: fd })
      navigate(`/events/${ev.event_code}`)
    } catch (e) { setError((e as Error).message); setBusy(false) }
  }

  const step = result?.ok ? 3 : result ? 2 : 1
  const reset = () => { setFile(null); setResult(null); setError(null) }

  return (
    <div className="rise max-w-[1100px]">
      <PageHeader title="New event" sub="Upload your guest list. Nothing is created and nobody is emailed until you confirm." back={{ to: '/', label: 'Home' }} />

      <ol className="grid grid-cols-3 gap-2 mb-6" aria-label="Steps">
        {['Upload the Excel file', 'We check every row', 'Create the event'].map((s, i) => {
          const n = i + 1, done = n < step, cur = n === step
          return (
            <li key={s} className={`flex items-center gap-2.5 rounded-xl px-3 py-2.5 border ${cur ? 'border-accent/50 bg-accent/10' : 'border-line bg-surface/60'}`}>
              <span className={`grid place-items-center size-6 shrink-0 rounded-full text-[12px] font-bold ${done ? 'bg-ok text-ground' : cur ? 'bg-accent text-accent-ink' : 'bg-raise text-soft'}`}>{done ? <Icon name="check" size={13} /> : n}</span>
              <span className={`text-[13px] font-medium leading-tight ${done || cur ? '' : 'text-soft'}`}>{s}</span>
            </li>
          )
        })}
      </ol>

      {!result && (
        <div className="grid lg:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start">
          <label
            className={`flex flex-col items-center justify-center text-center min-h-72 rounded-2xl border-2 border-dashed p-8 cursor-pointer transition-colors ${drag ? 'border-accent bg-accent/10' : 'border-line bg-surface/60 hover:border-accent/60'}`}
            onDragOver={e => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
            onDrop={e => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) check(f) }}>
            <input type="file" accept=".xlsx" className="sr-only" onChange={e => { const f = e.target.files?.[0]; if (f) check(f); e.target.value = '' }} />
            <span className="grid place-items-center size-14 rounded-2xl bg-accent/14 text-accent mb-4"><Icon name="upload" size={26} /></span>
            <span className="text-[18px] font-bold">{busy ? 'Checking every row…' : 'Drop your guest list here'}</span>
            <span className="text-soft mt-1">{file && busy ? file.name : 'or click to choose an .xlsx file'}</span>
          </label>
          <Card title="What the file needs" icon="file">
            <p className="font-semibold text-[14px]">Sheet “Guests”</p>
            <p className="text-soft text-[14px] mb-3">guest_id, name, email, vip (Yes/No)</p>
            <p className="font-semibold text-[14px]">Sheet “Event”, one row</p>
            <p className="text-soft text-[14px] mb-4">event_id, event_name, venue_capacity, host_email, reminder_gap_minutes, rsvp_window_minutes</p>
            <p className="text-[13px] text-soft mb-2">No file handy? Try one of these:</p>
            <div className="flex flex-col gap-2">
              <a className="btn btn-small justify-start" href="/samples/demo_EV-DEMO.xlsx" download><Icon name="download" size={14} />12-guest demo (works)</a>
              <a className="btn btn-small justify-start" href="/samples/invalid_missing_email.xlsx" download><Icon name="download" size={14} />File with mistakes (to see checks)</a>
            </div>
          </Card>
        </div>
      )}
      {error && <div className="mt-4"><Notice tone="bad" icon="alert">{error}</Notice></div>}

      {result && !result.ok && (
        <Card className="!border-bad/30">
          <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
            <div>
              <h2 className="text-[19px] font-bold">{result.errors.length} thing{result.errors.length === 1 ? '' : 's'} to fix in {file?.name}</h2>
              <p className="text-soft mt-1">Nothing was created and no guest was emailed.{result.host_notified && <> The host ({result.host_notified}) has been sent this list{result.mode !== 'live' && ' (test mode)'}.</>}</p>
            </div>
            <button className="btn" onClick={reset}><Icon name="upload" size={15} />Upload a fixed file</button>
          </div>
          <ol className="space-y-2">{result.errors.map((e, i) => <li key={i} className="flex gap-3 rounded-xl bg-bad/10 px-4 py-3"><Icon name="x" size={16} className="text-bad mt-0.5" /><span>{e.text}</span></li>)}</ol>
          {result.warnings.length > 0 && <ul className="mt-3 space-y-1">{result.warnings.map((w, i) => <li key={i} className="text-warn text-[14px]">{w.text}</li>)}</ul>}
        </Card>
      )}

      {result?.ok && result.event && (
        <div className="space-y-5">
          <Card>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 mb-1"><Tag tone="ok"><Icon name="check" size={12} />All rows look good</Tag><span className="text-[13px] text-soft">{result.event.event_code}</span></div>
                <h2 className="text-[22px] font-bold">{result.event.name}</h2>
                <p className="text-soft">Final report goes to {result.event.host_email}</p>
              </div>
              <div className="flex gap-2">
                <button className="btn" onClick={reset}>Choose another file</button>
                <button className="btn btn-accent" disabled={busy} onClick={create}><Icon name="check" size={16} />{busy ? 'Creating…' : 'Create event'}</button>
              </div>
            </div>
            <p className="text-[13px] text-soft mt-3">Creating saves a draft. You send the invitations from the next screen{health?.email_mode === 'live' ? '.' : ' (test mode: they are recorded, not delivered).'}</p>
          </Card>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
            <Stat label="Guests" value={result.summary.guest_count} icon="users" sub={`${result.summary.vip_count} VIPs`} />
            <Stat label="Seats" value={result.event.venue_capacity} icon="grid" tone="ok" sub="plus-ones included" />
            <Stat label="RSVP window" value={`${result.event.rsvp_window_minutes}m`} icon="clock" tone="info" sub="after invitations go out" />
            <Stat label="Reminders" value={`every ${result.event.reminder_gap_minutes}m`} icon="refresh" tone="warn" sub="two at most per guest" />
          </div>
          {result.warnings.length > 0 && <Notice tone="warn" icon="alert">{result.warnings.map(w => w.text).join(' ')}</Notice>}
          <Card title={`Guest list (${result.guests.length})`} icon="users" pad={false}>
            <div className="overflow-x-auto max-h-[420px] border-t border-line">
              <table className="data">
                <thead><tr><th>Guest</th><th className="hidden sm:table-cell">Email</th><th>VIP</th></tr></thead>
                <tbody>{result.guests.map(g => (
                  <tr key={g.guest_code}><td><div className="flex items-center gap-3"><Avatar name={g.name} vip={g.is_vip} /><span className="font-medium">{g.name}</span></div></td>
                    <td className="hidden sm:table-cell text-soft">{g.email}</td><td>{g.is_vip ? <Tag tone="warn">VIP</Tag> : ''}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </Card>
        </div>
      )}
    </div>
  )
}
