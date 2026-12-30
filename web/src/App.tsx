import { useEffect, useState } from "react"
import {
  AudioLines, CalendarDays, ChevronRight, Clock3, Languages,
  MapPin, Search, Wrench, X,
} from "lucide-react"
import { CallSimulator } from "@/components/CallSimulator"
import { simulatorApi, subscribeRoster, type Roster } from "@/lib/api"
import { Schedule } from "@/components/Schedule"
import { ReviewHistory, Reviews } from "@/components/ReviewQueue"
import { Button } from "@/components/ui/button"
import { boardDays, movedDay, queueView, timeRange, type Period, type Visit } from "@/lib/queue"
import { goTo, usePage, type Page } from "@/lib/usePage"
import { cn } from "@/lib/utils"

const api = simulatorApi(window.location.origin)
const periods: Period[] = ["All", "Morning", "Afternoon"]
const colors = ["bg-orange-100 text-orange-900", "bg-blue-100 text-blue-900",
  "bg-teal-100 text-teal-900", "bg-violet-100 text-violet-900", "bg-rose-100 text-rose-900"]

const titles: Record<Page, string> = { calls: "Call queue", schedule: "Technician schedule", reviews: "Reviews" }

function tomorrow() {
  const india = new Date(Date.now() + 86_400_000)
  return india.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short", day: "numeric", month: "short" })
}

function VisitDetails({ visit, roster }: { visit: Visit, roster: Roster }) {
  const active = roster.slots.some(slot => slot.visit_id === visit.id)
  const moved = movedDay(roster.slots, visit.id)
  const details = [
    { icon: Wrench, label: "Appliance", value: visit.appliance },
    { icon: MapPin, label: "Location", value: visit.area + ", Bengaluru" },
    { icon: Clock3, label: "Booked time", value: active ? (moved && moved + ", ") + timeRange(visit.hour) + " IST" : "Cancelled" },
    { icon: Languages, label: "Booking language", value: visit.language ?? "No preference saved" },
  ]
  return (
    <aside aria-label="Visit details" className="panel overflow-hidden lg:sticky lg:top-6">
      <div className="relative isolate overflow-hidden bg-[#23204d] p-6 text-white">
        <div aria-hidden className="absolute inset-y-0 -right-4 -z-10 flex items-center gap-1 opacity-45">
          {Array.from({ length: 27 }, (_, i) => (
            <span key={i} className="w-1 rounded-full bg-indigo-300"
              style={{ height: 5 + i * (2.4 + 2 * Math.sin(i * 0.54)) }} />
          ))}
        </div>
        <p className="mb-5 text-xs font-semibold tracking-widest text-indigo-200 uppercase">Visit details</p>
        <h2 className="text-2xl font-semibold">{visit.customer}</h2>
        <div className="mt-1 text-sm text-indigo-200">{visit.id}</div>
      </div>
      <dl className="divide-y divide-slate-100 px-6">
        {details.map(({ icon: Icon, label, value }) => (
          <div key={label} className="grid grid-cols-[26px_1fr] items-center gap-x-2 py-4">
            <Icon size={18} className="row-span-2 text-slate-500" aria-hidden />
            <dt className="text-xs text-slate-500">{label}</dt>
            <dd className="mt-0.5 text-sm font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      <CallSimulator key={visit.id} visit={visit} roster={roster} />
      <div className="mx-5 mb-4"><ReviewHistory key={visit.id} id={visit.id}
        revision={roster.reviews.find(r => r.visit_id === visit.id)?.revision} /></div>
    </aside>
  )
}

export function App() {
  const [period, setPeriod] = useState<Period>("All")
  const [query, setQuery] = useState("")
  const [selected, setSelected] = useState<string>()
  const [data, setData] = useState<Roster>()
  const { page, caseId } = usePage()
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)

  useEffect(() => subscribeRoster(api, setData, setError), [attempt])

  if (!data) return (
    <main className="panel mx-auto mt-12 max-w-lg space-y-4 p-6">
      <h1 className="text-xl font-semibold">DoorStepAI call queue</h1>
      {error ? <>
        <p role="alert">{error}</p>
        <p className="text-sm text-slate-600">From the project folder, run</p>
        <code className="block rounded-lg bg-slate-100 p-3 text-sm">python -m uvicorn backend.main:app</code>
        <Button onClick={() => { setError(""); setAttempt(x => x + 1) }}>Retry connection</Button>
      </> : <p role="status">Loading visits...</p>}
    </main>
  )
  const { matches, current } = queueView(data.visits, query, period, selected)
  const active = new Set(data.slots.map(s => s.visit_id))
  const day = boardDays(data.slots)[0]
  const links: Record<Page, string> = { calls: "Call queue", schedule: "Schedule", reviews: "Reviews (" + data.reviews.length + ")" }

  return (
    <>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-4 sm:px-8">
          <div className="rounded-xl bg-primary p-2 text-white"><AudioLines aria-hidden /></div>
          <span className="text-xl font-bold tracking-tight">DoorStepAI</span>
          <span className="ml-2 hidden border-l border-slate-200 pl-5 text-sm text-slate-500 sm:block">Service operations</span>
          <span className="ml-auto rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-900">
            {data.demo ? "Mock data" : data.operator}
          </span>
        </div>
        <nav aria-label="Pages" className="mx-auto flex max-w-6xl gap-1 px-2 sm:px-6">
          {(Object.keys(links) as Page[]).map(p => (
            <a key={p} href={"#" + p} aria-current={page === p ? "page" : undefined}
              className="border-b-2 border-transparent px-3 py-2.5 text-sm font-medium text-slate-600 hover:text-primary focus-visible:outline-2 focus-visible:outline-primary aria-[current=page]:border-primary aria-[current=page]:text-primary">
              {links[p]}
            </a>
          ))}
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-7 sm:px-8 sm:py-10">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-3xl font-bold tracking-tight">{titles[page]}</h1>
            <p className="mt-1.5 text-sm text-slate-600">{active.size} reserved visits · {data.waiting.length} waiting · {data.reviews.length} for review</p>
          </div>
          <p className="flex items-center gap-2 text-sm font-medium">
            <CalendarDays size={17} className="text-primary" aria-hidden /> {day ?? tomorrow()} · IST
          </p>
        </div>
        {error && <p role="alert" className="mb-3 text-sm text-red-700">
          Showing last saved schedule. {error}{" "}
          <button className="underline" onClick={() => setAttempt(x => x + 1)}>Retry connection</button>
        </p>}
        {page === "reviews" ? <Reviews data={data} caseId={caseId} refresh={() => setAttempt(x => x + 1)} />
          : page === "schedule" ? <Schedule data={data} select={id => {
          setSelected(id); setQuery(""); setPeriod("All"); goTo("calls")
        }} openCase={id => goTo("reviews", id)} /> : <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
          <section className="panel overflow-hidden" aria-label="Repair visits">
            <div className="flex flex-wrap items-center justify-between gap-3 p-4">
              <label className="flex min-w-0 flex-auto items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 focus-within:ring-2 focus-within:ring-primary">
                <Search size={17} className="text-slate-500" aria-hidden />
                <input type="search" value={query} onChange={e => setQuery(e.target.value)}
                  aria-label="Search visits" placeholder="Search visits" className="w-full min-w-0 text-sm outline-none" />
              </label>
              <div className="flex gap-1" role="group" aria-label="Time of day">
                {periods.map(p => (
                  <Button key={p} aria-pressed={period === p} variant={period === p ? "default" : "ghost"}
                    onClick={() => setPeriod(p)}>{p}</Button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-[1fr_114px_20px] gap-2 bg-slate-50 px-5 py-3 text-xs font-semibold text-slate-600 sm:grid-cols-[1.2fr_1fr_112px_20px]">
              <span>Customer ({matches.length})</span><span className="hidden sm:block">Appliance</span><span>Time · IST</span>
            </div>
            <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto lg:max-h-none">
              {matches.map(visit => (
                <button key={visit.id} aria-pressed={current?.id === visit.id}
                  onClick={() => setSelected(visit.id)}
                  className="grid w-full cursor-pointer grid-cols-[1fr_114px_20px] items-center gap-2 px-5 py-3 text-left text-sm hover:bg-slate-50 focus-visible:outline-offset-[-3px] focus-visible:outline-primary aria-pressed:bg-indigo-50 aria-pressed:shadow-[inset_3px_0_0_#5146d8] sm:grid-cols-[1.2fr_1fr_112px_20px]">
                  <span className="flex items-center gap-3">
                    <span aria-hidden className={cn("hidden size-9 shrink-0 place-items-center rounded-full text-xs font-semibold sm:grid", colors[Number(visit.id.slice(-1)) % colors.length])}>
                      {visit.customer.split(" ").map(word => word[0]).join("")}
                    </span>
                    <span className="font-semibold">{visit.customer}
                      <span className="mt-0.5 block text-xs font-normal text-slate-500">{visit.area}</span>
                    </span>
                  </span>
                  <span className="hidden text-slate-600 sm:block">{visit.appliance}</span>
                  <span className="text-slate-600">{active.has(visit.id) ? timeRange(visit.hour) : "Cancelled"}
                    <span className="block text-xs text-indigo-700">{movedDay(data.slots, visit.id)}</span>
                  </span>
                  <ChevronRight size={16} aria-hidden className={current?.id === visit.id ? "text-primary" : "text-slate-400"} />
                </button>
              ))}
            </div>
            {!current && <div className="p-10 text-center">
              <p role="status" className="mb-3">No visits match your filters.</p>
              <Button variant="ghost" onClick={() => { setQuery(""); setPeriod("All") }}><X size={16} />Clear filters</Button>
            </div>}
          </section>
          {current && <VisitDetails visit={current} roster={data} />}
        </div>}
      </main>
    </>
  )
}
