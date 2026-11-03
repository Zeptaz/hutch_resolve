import { Fragment, useCallback, useEffect, useState } from 'react'
import { PhoneCall, PhoneOff, RefreshCw } from 'lucide-react'
import { phoneApi, type PhoneCallDetail, type PhoneCallRow } from '@/api/endpoints'
import { EmptyState, ErrorState, LoadingState } from '@/components/states'
import { Button } from '@/components/ui/button'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'

const POLL_MS = 5000

const STATE_LABEL: Record<string, string> = {
  AWAITING_ID: 'Waiting for retailer ID',
  VERIFIED_CALLER: 'Verified (number + ID)',
  AWAITING_OTP: 'Waiting for SMS code',
  VERIFIED_STRONG: 'Verified (with SMS code)',
  LOCKED: 'Locked, sent to agent',
}

const INTENT_LABEL: Record<string, string> = {
  WALLET_BALANCE: 'Balance',
  TRANSACTIONS: 'Transactions',
  PIN_RESET: 'PIN reset',
  AGENT: 'Asked for agent',
  GOODBYE: 'Goodbye',
  REPEAT: 'Repeat',
  OTHER: 'Unclear',
}

function money(cents: number | null) {
  return cents == null ? '—' : `LKR ${(cents / 100).toFixed(2)}`
}

function outcome(row: PhoneCallRow) {
  if (row.active) return { label: 'In progress', tone: 'bg-emerald-100 text-emerald-900' }
  const d = row.disposition ?? 'hangup'
  if (d.startsWith('transfer')) return { label: 'Transferred to agent', tone: 'bg-amber-100 text-amber-900' }
  if (d === 'fallback') return { label: 'AI unavailable, sent to agent', tone: 'bg-red-100 text-red-900' }
  return { label: 'Completed by AI', tone: 'bg-sky-100 text-sky-900' }
}

function Timeline({ id }: { id: string }) {
  const [detail, setDetail] = useState<PhoneCallDetail | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const controller = new AbortController()
    phoneApi.getCall(id, controller.signal).then(setDetail, (e) => !controller.signal.aborted && setError(e))
    return () => controller.abort()
  }, [id])
  if (error) return <ErrorState title="Could not load this call" error={error} />
  if (!detail) return <LoadingState label="Loading call…" />
  return (
    <div className="space-y-3 px-4 py-3 text-sm">
      <ol className="space-y-1">
        {detail.timeline.map((step, i) => (
          <li key={i} className="flex gap-3">
            <span className="w-20 shrink-0 font-mono text-xs text-muted-foreground">{new Date(step.at).toLocaleTimeString()}</span>
            <span>
              {step.kind === 'SPEECH' && <>Caller asked: <b>{INTENT_LABEL[step.intent ?? ''] ?? step.intent}</b></>}
              {step.kind === 'KEYPAD' && (
                <>Keypad <b>{step.intent?.replace('_', ' ')}</b> ({String(step.detail?.digit_count ?? 0)} digits) →{' '}
                  {STATE_LABEL[String(step.detail?.state_after ?? '')] ?? String(step.detail?.state_after ?? '')}</>
              )}
              {step.kind === 'OPENING' && <>Call opened</>}
              {step.kind === 'LIFECYCLE' && <>Voice {step.intent}</>}
            </span>
          </li>
        ))}
      </ol>
      {detail.actions.length > 0 && (
        <div className="rounded-md border p-3">
          <p className="mb-1 font-semibold">Actions</p>
          {detail.actions.map((a) => (
            <p key={a.id}>
              {a.action_type.replaceAll('_', ' ').toLowerCase()}: <b>{a.status}</b>
              {a.receipt_digest && <span className="ml-2 font-mono text-xs">receipt {a.receipt_digest.slice(0, 12)}…</span>}
            </p>
          ))}
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        Transcripts and typed digits are not stored. Cost uses price table {detail.price_version ?? '—'}.
      </p>
    </div>
  )
}

export function PhoneCallsRoute() {
  const [rows, setRows] = useState<PhoneCallRow[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [open, setOpen] = useState<string | null>(null)

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const data = await phoneApi.listCalls(signal)
      setRows(data.items)
      setError(null)
    } catch (e) {
      if (!signal?.aborted) setError(e)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    const timer = window.setInterval(() => void load(controller.signal), POLL_MS)
    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [load])

  if (error && !rows) return <ErrorState title="Could not load phone calls" error={error} onRetry={() => void load()} />
  if (!rows) return <LoadingState label="Loading phone calls…" />

  const active = rows.filter((r) => r.active).length
  return (
    <div className="flex min-h-0 flex-col">
      <div className="flex items-center justify-between gap-3 border-b px-4 py-3">
        <div>
          <h2 className="text-base font-semibold">Retail hotline calls</h2>
          <p className="text-xs text-muted-foreground">{active} in progress · refreshes every 5 seconds</p>
        </div>
        <Button variant="ghost" size="sm" onClick={() => void load()}>
          <RefreshCw aria-hidden /> Refresh
        </Button>
      </div>
      {rows.length === 0 ? (
        <EmptyState title="No phone calls yet" description="Calls to the retail hotline appear here as they happen." />
      ) : (
        <table className="w-full text-sm">
          <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2">Started</th>
              <th className="px-2 py-2">Caller</th>
              <th className="px-2 py-2">Identity</th>
              <th className="px-2 py-2">Asked for</th>
              <th className="px-2 py-2">Outcome</th>
              <th className="px-2 py-2 text-right">Model cost</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const o = outcome(row)
              return (
                <Fragment key={row.id}>
                  <tr
                    className={cn('cursor-pointer border-b hover:bg-muted/40', open === row.id && 'bg-muted/40')}
                    onClick={() => setOpen(open === row.id ? null : row.id)}
                  >
                    <td className="px-4 py-2 whitespace-nowrap">
                      {row.active ? <PhoneCall className="mr-1 inline size-4 text-emerald-600" aria-hidden /> : <PhoneOff className="mr-1 inline size-4 text-muted-foreground" aria-hidden />}
                      {formatDateTime(row.created_at)}
                    </td>
                    <td className="px-2 py-2 font-mono text-xs">{row.caller_masked}</td>
                    <td className="px-2 py-2">{STATE_LABEL[row.identity_state] ?? row.identity_state}</td>
                    <td className="px-2 py-2">{row.intents.map((i) => INTENT_LABEL[i] ?? i).join(', ') || '—'}</td>
                    <td className="px-2 py-2"><span className={cn('rounded-full px-2 py-0.5 text-xs', o.tone)}>{o.label}</span></td>
                    <td className="px-2 py-2 text-right font-mono text-xs">{money(row.cost_lkr_cents)}</td>
                  </tr>
                  {open === row.id && (
                    <tr className="border-b bg-muted/20">
                      <td colSpan={6}><Timeline id={row.id} /></td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      )}
    </div>
  )
}
