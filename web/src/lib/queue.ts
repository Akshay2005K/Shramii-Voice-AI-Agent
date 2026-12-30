import type { Language, Roster, Slot } from "./api.ts"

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

// The board covers tomorrow and the day after it.
export function boardDays(slots: Pick<Slot, "service_date">[]) {
  const first = slots.map(s => s.service_date).sort()[0]
  if (!first) return []
  const next = new Date(first + "T00:00:00Z")
  next.setUTCDate(next.getUTCDate() + 1)
  return [first, next.toISOString().slice(0, 10)]
}

/** The visit's day, only if it was moved past tomorrow. */
export function movedDay(slots: Slot[], id: string) {
  const day = slots.find(s => s.visit_id === id)?.service_date
  return day && day !== boardDays(slots)[0] ? dayLabel(day) : ""
}

export function dayLabel(day: string, language: Language | null = "English") {
  return new Date(day + "T00:00:00Z").toLocaleDateString(language === "Hindi" ? "hi-IN" : "en-IN",
    { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" })
}

export const timeLabel = (h: number) => (h % 12 || 12) + (h < 12 ? " AM" : " PM")

export function timeRange(hour: number) {
  return timeLabel(hour) + " – " + timeLabel(hour + 2)
}
