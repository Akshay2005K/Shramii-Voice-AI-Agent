import { useState } from "react"
import { Button } from "@/components/ui/button"
import type { Roster } from "@/lib/api"
import { boardDays, dayLabel, timeRange } from "@/lib/queue"

export function Schedule({ data, select, openCase }: {
  data: Roster, select: (id: string) => void, openCase: (id: string) => void
}) {
  const visits = new Map(data.visits.map(v => [v.id, v]))
  const [later, setLater] = useState(false)
  const days = boardDays(data.slots)
  const slots = data.slots.filter(s => s.service_date === days[Number(later)])
  const confirmed = slots.filter(s => s.finalized).length
  return <section aria-label="Technician schedule" className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="text-sm text-slate-600">
        {confirmed} confirmed · {slots.length - confirmed} provisional · {data.technicians.length * 4 - slots.length} open
      </p>
      <div className="flex gap-1" role="group" aria-label="Day">
        {days.map((day, i) => (
          <Button key={day} aria-pressed={later === !!i} variant={later === !!i ? "default" : "ghost"}
            onClick={() => setLater(!!i)}>{dayLabel(day)}</Button>
        ))}
      </div>
    </div>
    <div className="grid gap-4 md:grid-cols-3">
      {data.technicians.map(tech => <article key={tech.id} className="panel overflow-hidden">
        <h2 className="bg-[#23204d] px-5 py-4 font-semibold text-white">{tech.name}</h2>
        {[9, 11, 14, 16].map(hour => {
          const slot = slots.find(s => s.technician_id === tech.id && s.hour === hour)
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
