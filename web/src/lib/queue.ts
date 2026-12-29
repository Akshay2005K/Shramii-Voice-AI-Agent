import type { Language } from "./api.ts"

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

export function timeRange(hour: number) {
  const label = (h: number) => (h % 12 || 12) + (h < 12 ? " AM" : " PM")
  return label(hour) + " – " + label(hour + 2)
}
