export type Dietary = { label: string; count: number; detail: string }

export type EventSummary = {
  event_code: string; name: string; status: 'DRAFT' | 'ACTIVE' | 'CLOSING' | 'CLOSED'
  venue_capacity: number; host_email: string; reminder_gap_minutes: number; rsvp_window_minutes: number
  created_at: string; started_at: string | null; closes_at: string | null; closed_at: string | null
  upload_warnings: string[]; source_filename: string | null; counts: Record<string, number>
  invited: number; attending_guests: number; plus_ones: number; requested_seats: number; confirmed_headcount: number
  pending: number; waitlisted: number; vip_total: number; vip_replied: number; vip_attending: number
  delivery_problems: number; escalations: number; attention: string[]
}

export type Guest = {
  guest_code: string; name: string; email: string; is_vip: boolean; status: string; plus_ones: number; party_size: number
  dietary: Dietary[]; do_not_contact: boolean; reminders_sent: number; clarification_sent: boolean; delivery_failed: boolean
  reply_order_at: string | null; last_reply_at: string | null; last_contacted_at: string | null; status_reason: string | null
  last_email: { kind: string; status: string; at: string } | null
}

export type Outbound = { id: number; kind: string; guest_code: string | null; to: string; subject: string; body: string; status: string; attempts: number; error: string | null; created_at: string; sent_at: string | null }
export type Inbound = { id: number; guest_code: string | null; from: string; subject: string; reply_text: string; received_at: string; source: string; match_status: string; match_method: string | null; interpreter: string | null; interpretation: Record<string, unknown> | null; decision: string | null }

export type Issue = { sheet: string; row: number | null; column: string | null; message: string; text: string }
export type Validation = {
  ok: boolean; errors: Issue[]; warnings: Issue[]; host_notified: string | false; mode: string
  event: { event_code: string; name: string; venue_capacity: number; host_email: string; reminder_gap_minutes: number; rsvp_window_minutes: number } | null
  guests: { guest_code: string; name: string; email: string; is_vip: boolean; row: number }[]
  summary: { guest_count: number; vip_count: number }
}

export type Health = {
  email_mode: string; live_email_ready: boolean; live_email_missing: string[]; interpreter: string; auth_required: boolean
  email_auth: string; oauth_configured: boolean; email_account: string | null; recipient_allowlist: string[]
  worker: { alive: boolean; last_beat_seconds_ago: number | null; ticks: number; last_error: string | null }
}

const TOKEN_KEY = 'bb_access_token'
export function getToken(): string { try { return localStorage.getItem(TOKEN_KEY) || '' } catch { return '' } }
export function setToken(t: string) { try { localStorage.setItem(TOKEN_KEY, t) } catch { /* storage unavailable */ } }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const tok = getToken()
  if (tok) headers.set('Authorization', `Bearer ${tok}`)
  if (init.body && !(init.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : j.detail?.message ? `${j.detail.message}: ${(j.detail.errors || []).join('; ')}` : JSON.stringify(j.detail)
    } catch { /* not json */ }
    throw new ApiError(res.status, msg)
  }
  return res.json() as Promise<T>
}

export async function download(path: string, filename: string) {
  const tok = getToken()
  const res = await fetch(path, { headers: tok ? { Authorization: `Bearer ${tok}` } : {} })
  if (!res.ok) throw new ApiError(res.status, 'Download failed')
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url; a.download = filename; a.click()
  URL.revokeObjectURL(url)
}

export const fmt = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—'
