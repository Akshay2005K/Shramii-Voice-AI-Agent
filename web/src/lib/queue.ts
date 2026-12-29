export type Period = "All" | "Morning" | "Afternoon"

export type Visit = {
  id: string
  customer: string
  area: string
  appliance: string
  hour: number
  language: "English" | "Hindi"
}

export const visits: Visit[] = [
  { id: "SR-1001", customer: "Aditi Rao", area: "Jayanagar", appliance: "Washing machine", hour: 9, language: "English" },
  { id: "SR-1002", customer: "Arjun Sharma", area: "BTM Layout", appliance: "Air conditioner", hour: 9, language: "Hindi" },
  { id: "SR-1003", customer: "Divya Nair", area: "Banashankari", appliance: "Refrigerator", hour: 9, language: "English" },
  { id: "SR-1004", customer: "Karan Mehta", area: "JP Nagar", appliance: "Microwave", hour: 11, language: "Hindi" },
  { id: "SR-1005", customer: "Nisha Patel", area: "Koramangala", appliance: "Air conditioner", hour: 11, language: "Hindi" },
  { id: "SR-1006", customer: "Rohan Kumar", area: "Indiranagar", appliance: "Refrigerator", hour: 11, language: "English" },
  { id: "SR-1007", customer: "Meera Joshi", area: "HSR Layout", appliance: "Washing machine", hour: 14, language: "Hindi" },
  { id: "SR-1008", customer: "Sanjay Prasad", area: "Wilson Garden", appliance: "Water purifier", hour: 14, language: "English" },
  { id: "SR-1009", customer: "Priya Iyer", area: "Basavanagudi", appliance: "Microwave", hour: 16, language: "English" },
  { id: "SR-1010", customer: "Vikram Singh", area: "Richmond Town", appliance: "Air conditioner", hour: 16, language: "Hindi" },
]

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
