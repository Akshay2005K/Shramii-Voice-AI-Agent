import type { Language, Roster } from "./api.ts"

export type Period = "All" | "Morning" | "Afternoon"

export type Visit = {
  id: string
  customer: string
  area: string
  appliance: string
  hour: number
  language: Language | null
  customer_id: string
}

export function queueView(items: Visit[], query: string, period: Period, selectedId?: string) {
  const term = query.trim().toLowerCase()
  const matches = items.filter(({ id, customer, area, appliance, hour }) => {
    const time = hour < 12 ? "Morning" : "Afternoon"
    return (period === "All" || period === time) &&
      [id, customer, area, appliance].some(value => value.toLowerCase().includes(term))
  })
  return { matches, current: matches.find(visit => visit.id === selectedId) ?? matches[0] }
}

// Mirror backend.scheduling.WINDOWS. The server rechecks capacity on submission.
export function timeOptions({ slots, technicians }: Pick<Roster, "slots" | "technicians">, id: string, move: boolean) {
  const current = slots.find(s => s.visit_id === id)
  if (!current) return []
  return [9, 11, 14, 16].map(hour => {
    const booked = current.hour === hour
    const occupied = slots.filter(s => s.service_date === current.service_date && s.hour === hour)
    const full = !booked && technicians.every(t => occupied.some(s => s.technician_id === t.id))
    return { hour, booked, full, disabled: full || (booked && move) }
  })
}

export const timeLabel = (h: number) => (h % 12 || 12) + (h < 12 ? " AM" : " PM")

export function timeRange(hour: number) {
  return timeLabel(hour) + " – " + timeLabel(hour + 2)
}
