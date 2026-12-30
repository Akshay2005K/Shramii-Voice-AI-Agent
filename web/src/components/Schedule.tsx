import type { Roster } from "@/lib/api"
import { timeRange } from "@/lib/queue"

export function Schedule({ data, select, openCase }: {
  data: Roster, select: (id: string) => void, openCase: (id: string) => void
}) {
  const visits = new Map(data.visits.map(v => [v.id, v]))
  const confirmed = data.slots.filter(s => s.finalized).length
  return <section aria-label="Technician schedule" className="space-y-5">
    <p className="text-sm text-slate-600">
      {confirmed} confirmed · {data.slots.length - confirmed} provisional · {data.technicians.length * 4 - data.slots.length} open
    </p>
    <div className="grid gap-4 md:grid-cols-3">
      {data.technicians.map(tech => <article key={tech.id} className="panel overflow-hidden">
        <h2 className="bg-[#23204d] px-5 py-4 font-semibold text-white">{tech.name}</h2>
        {[9, 11, 14, 16].map(hour => {
          const slot = data.slots.find(s => s.technician_id === tech.id && s.hour === hour)
          const visit = slot && visits.get(slot.visit_id)
          return <div key={hour} className="min-h-32 border-b border-slate-100 p-4">
            <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-600">
              {timeRange(hour)}
              <span className={slot?.finalized ? "text-teal-700" : "text-slate-500"}>
                {slot ? slot.finalized ? "Confirmed" : "Provisional" : "Open"}
              </span>
            </div>
            {slot && <button className="mt-2 w-full cursor-pointer text-left text-sm hover:underline"
              onClick={() => select(slot.visit_id)}>
              <strong>{visit?.customer ?? slot.visit_id}</strong>
              <span className="block text-slate-600">{visit?.appliance} · {visit?.area}</span>
              <span className="mt-1 block text-xs text-indigo-700">{slot.reason}</span>
            </button>}
          </div>
        })}
      </article>)}
    </div>
    <div className="grid gap-4 md:grid-cols-2">
      <section className="panel p-5">
        <h2 className="mb-3 font-semibold">Waiting list · {data.waiting.length}</h2>
        {data.waiting.map(w => <p key={w.position} className="py-1 text-sm">{w.position}. {w.customer} · {w.appliance}</p>)}
        {!data.waiting.length && <p className="text-sm text-slate-500">No customers waiting.</p>}
      </section>
      <section className="panel p-5">
        <h2 className="mb-3 font-semibold">Human review · {data.reviews.length}</h2>
        {data.reviews.map(r => <button key={r.visit_id} onClick={() => openCase(r.visit_id)}
          className="block cursor-pointer py-1 text-left text-sm hover:underline">
          {visits.get(r.visit_id)?.customer ?? r.visit_id} · {r.reason}
        </button>)}
        {!data.reviews.length && <p className="text-sm text-slate-500">No reviews requested.</p>}
      </section>
    </div>
  </section>
}
