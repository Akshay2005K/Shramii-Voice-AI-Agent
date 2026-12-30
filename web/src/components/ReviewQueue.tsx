import { useEffect, useState } from "react"
import { AlertTriangle, ArrowLeft, CheckCircle2, History } from "lucide-react"
import { simulatorApi, type Review, type ReviewAction, type ReviewEvent, type Roster } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { timeRange, type Visit } from "@/lib/queue"
import { useCall } from "@/lib/useCall"
import { goTo } from "@/lib/usePage"
import { Transcript } from "./Transcript"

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

const isUrgent = (r: Review) => r.reason === "Urgent appliance issue"

function Reason({ review }: { review: Review }) {
  return <p className={isUrgent(review) ? "font-medium text-red-700" : "text-amber-800"}>
    {isUrgent(review) && <AlertTriangle size={16} className="mr-1 inline" aria-hidden />}{review.reason}
  </p>
}

function Conversation({ id }: { id: string }) {
  const { call, unavailable } = useCall(id)
  if (!call) return <p role="status" className="p-5 text-sm">
    {unavailable ? "Could not load the conversation. Retrying…" : "Loading conversation…"}</p>
  if (!call.version) return <p className="p-5 text-sm">No conversation is saved for this visit.</p>
  return <div role="log" aria-label="Conversation" tabIndex={0}
    className="max-h-[28rem] space-y-4 overflow-y-auto bg-slate-50 px-5 py-4">
    <Transcript turns={call.turns} />
  </div>
}

type Change = (review: Review, action: ReviewAction, note?: string) => Promise<boolean>

function CasePage({ review, visit, data, busy, change }: {
  review: Review, visit?: Visit, data: Roster, busy: boolean, change: Change
}) {
  const [note, setNote] = useState("")
  const mine = review.owner_id === data.operator
  const booked = data.slots.some(s => s.visit_id === review.visit_id)
  return <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
    <section className="panel overflow-hidden" aria-label="Case">
      <div className="space-y-1 border-b border-slate-200 p-5">
        <h2 className="text-lg font-semibold">{visit?.customer} · {visit?.appliance}</h2>
        <Reason review={review} />
        <p className="text-sm text-slate-600">
          {review.visit_id} · {visit?.area} · {visit && booked ? timeRange(visit.hour) + " IST" : "Cancelled"}
        </p>
      </div>
      <Conversation id={review.visit_id} />
    </section>
    <section className="panel space-y-3 p-5" aria-label="Your review">
      {mine ? <>
        <label className="block font-semibold">What did you do?
          <textarea className="mt-2 block w-full rounded-lg border border-slate-300 p-2 text-sm font-normal" rows={4}
            placeholder="For example: called the customer and explained the price." value={note}
            onChange={e => setNote(e.target.value)} maxLength={500} />
        </label>
        <Button className="w-full py-3" disabled={busy || !note.trim()}
          onClick={() => change(review, "resolved", note.trim())}>Mark as done</Button>
        <p className="text-xs text-slate-600">
          {!note.trim() && "Write a short note to finish. "}This does not change the booking or contact preferences.
        </p>
        <Button variant="ghost" className="w-full" disabled={busy} onClick={() => change(review, "released")}>
          Leave for someone else
        </Button>
      </> : review.owner_id ? <p className="text-sm">{review.owner_id} is reviewing this case. You can read it but not close it.</p>
        : <Button className="w-full py-3" disabled={busy} onClick={() => change(review, "claimed")}>Start review</Button>}
      <ReviewHistory id={review.visit_id} revision={review.revision} />
    </section>
  </div>
}

export function Reviews({ data, caseId, refresh }: { data: Roster, caseId?: string, refresh: () => void }) {
  const [message, setMessage] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  // The roster arrives just after a change. Hold the buttons until it does.
  const [changed, setChanged] = useState<Review>()
  const settling = !!changed && data.reviews.some(r => r.visit_id === changed.visit_id && r.revision === changed.revision)
  useEffect(() => setError(""), [caseId])

  const change: Change = async (review, action, note = "") => {
    setBusy(true)
    setError("")
    setMessage("")
    try {
      await api.change(review, action, note)
      setChanged(review)
      return true
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.")
      return false
    } finally {
      setBusy(false)
      refresh()
    }
  }
  const name = (r: Review) => data.visits.find(v => v.id === r.visit_id)?.customer ?? r.visit_id
  const status = <>
    <p role="status" className="text-sm font-medium text-teal-800 empty:hidden">{message}</p>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
  </>

  if (caseId) {
    const review = data.reviews.find(r => r.visit_id === caseId)
    return <div className="space-y-4">
      <Button variant="ghost" className="border border-slate-200 bg-white" onClick={() => goTo("reviews")}>
        <ArrowLeft size={16} aria-hidden />Back to reviews
      </Button>
      {status}
      {review ? <CasePage key={caseId} review={review} visit={data.visits.find(v => v.id === caseId)} data={data}
        busy={busy || settling} change={async (r, action, note) => {
          const saved = await change(r, action, note)
          if (saved && action !== "claimed") {
            setMessage(action === "resolved" ? name(r) + "'s case is done." : name(r) + "'s case is open for someone else.")
            goTo("reviews")
          }
          return saved
        }} /> : <p className="panel p-6">This case is already closed.</p>}
    </div>
  }

  const rows = [...data.reviews].sort((a, b) => Number(isUrgent(b)) - Number(isUrgent(a)) ||
    Date.parse(a.opened_at) - Date.parse(b.opened_at))
  return <section className="space-y-4" aria-label="Reviews">
    {status}
    {!rows.length && <div className="panel flex items-center gap-3 p-6"><CheckCircle2 className="text-teal-600" aria-hidden />No open cases.</div>}
    {rows.map(r => {
      const mine = r.owner_id === data.operator
      return <article key={r.visit_id} aria-label={name(r)}
        className="panel flex flex-wrap items-center justify-between gap-4 p-5">
        <div className="space-y-1">
          <h2 className="font-semibold">{name(r)} · {data.visits.find(v => v.id === r.visit_id)?.appliance}</h2>
          <Reason review={r} />
          <p className="text-xs text-slate-500">
            {r.visit_id} · {timestamp.format(new Date(r.opened_at))} IST{r.owner_id && " · " + (mine ? "With you" : "With " + r.owner_id)}
          </p>
        </div>
        <Button className="w-full sm:w-auto" variant={r.owner_id && !mine ? "ghost" : "default"} disabled={busy || settling}
          onClick={async () => { if (r.owner_id || await change(r, "claimed")) goTo("reviews", r.visit_id) }}>
          {mine ? "Continue review" : r.owner_id ? "View case" : "Review case"}
        </Button>
      </article>
    })}
  </section>
}
