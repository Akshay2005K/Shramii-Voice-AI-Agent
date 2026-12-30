import { useEffect, useState } from "react"
import { AlertTriangle, CheckCircle2, History } from "lucide-react"
import { simulatorApi, type Review, type ReviewAction, type ReviewEvent, type Roster } from "@/lib/api"
import { Button } from "@/components/ui/button"

const api = simulatorApi(window.location.origin)
const timestamp = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short",
})

export function ReviewHistory({ id, revision }: { id: string, revision?: number }) {
  const [open, setOpen] = useState(false)
  const [events, setEvents] = useState<ReviewEvent[]>()
  const [error, setError] = useState(false)
  useEffect(() => {
    if (!open) return
    let active = true
    setError(false)
    setEvents(undefined)
    api.history(id).then(result => { if (active) setEvents(result) })
      .catch(() => { if (active) setError(true) })
    return () => { active = false }
  }, [open, id, revision])
  return <div className="text-xs text-slate-600">
    <button type="button" className="inline-flex cursor-pointer items-center gap-1.5 py-2 font-medium hover:text-primary"
      aria-expanded={open} onClick={() => setOpen(!open)}><History size={14} />Review history</button>
    {open && (error ? <p role="alert">Could not load history. Close and reopen to retry.</p> :
      !events ? <p>Loading history…</p> : !events.length ? <p>No review events.</p> :
        <ol className="space-y-2 border-l border-slate-200 pl-3">
          {events.map(e => <li key={e.id} className="break-words">
            <strong>{e.actor} · {e.action.replace("_", " ")}</strong>
            <p>{timestamp.format(new Date(e.recorded_at))} IST · {e.reason}</p>
            {e.note && <p className="mt-1 text-slate-900">{e.note}</p>}
          </li>)}
        </ol>)}
  </div>
}

function Case({ review, operator, change }: {
  review: Review, operator: string, change: (action: ReviewAction, note: string) => Promise<void>
}) {
  const [note, setNote] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  async function submit(action: ReviewAction) {
    setBusy(true)
    setError("")
    try { await change(action, note.trim()) }
    catch (err) { setError(err instanceof Error ? err.message : "Update failed.") }
    finally { setBusy(false) }
  }
  if (!review.owner_id) return <>
    <Button disabled={busy} onClick={() => submit("claimed")}>Claim case</Button>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </>
  if (review.owner_id !== operator) return <p className="text-sm">Assigned to {review.owner_id}</p>
  return <div className="space-y-2">
    <label className="block text-sm font-medium">Resolution note
      <textarea className="mt-1 block w-full rounded-lg border border-slate-300 p-2 font-normal" rows={2}
        placeholder="What did you verify or do?" value={note} onChange={e => setNote(e.target.value)} maxLength={500} />
    </label>
    <p className="text-xs text-slate-600">Closing a case leaves bookings and contact preferences unchanged.</p>
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy || !note.trim()} onClick={() => submit("resolved")}>Resolve case</Button>
      <Button variant="ghost" disabled={busy} onClick={() => submit("released")}>Release case</Button>
    </div>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </div>
}

export function ReviewQueue({ data, select, refresh }: { data: Roster, select: (id: string) => void, refresh: () => void }) {
  const [message, setMessage] = useState("")
  const urgent = (r: Review) => r.reason === "Urgent appliance issue"
  const rows = [...data.reviews].sort((a, b) => Number(urgent(b)) - Number(urgent(a)) ||
    Date.parse(a.opened_at) - Date.parse(b.opened_at))
  return <section className="space-y-4" aria-label="Review queue">
    <p role="status" className="text-sm text-teal-800">{message}</p>
    {!rows.length && <div className="panel flex items-center gap-3 p-6"><CheckCircle2 className="text-teal-600" />No open cases.</div>}
    {rows.map(r => {
      const visit = data.visits.find(v => v.id === r.visit_id)
      return <article key={r.visit_id} className="panel grid gap-5 p-5 md:grid-cols-2">
        <div className="space-y-2">
          <p className="text-xs text-slate-500">{r.visit_id} · {timestamp.format(new Date(r.opened_at))} IST</p>
          <h2 className="font-semibold">{visit?.customer} · {visit?.appliance}</h2>
          <p className={urgent(r) ? "font-medium text-red-700" : "text-amber-800"}>
            {urgent(r) && <AlertTriangle size={16} className="mr-1 inline" />}{r.reason}
          </p>
          <button className="cursor-pointer text-sm font-medium text-primary underline" onClick={() => select(r.visit_id)}>
            Open visit and transcript
          </button>
          <ReviewHistory id={r.visit_id} revision={r.revision} />
        </div>
        <div>
          <Case key={r.revision} review={r} operator={data.operator} change={async (action, note) => {
            try {
              await api.change(r, action, note)
              setMessage(r.visit_id + " " + action + ".")
            } finally { refresh() }
          }} />
        </div>
      </article>
    })}
  </section>
}
