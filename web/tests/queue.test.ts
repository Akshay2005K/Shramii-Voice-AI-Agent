import assert from "node:assert/strict"
import test from "node:test"
import { boardDays, dayLabel, movedDay, queueView, timeOptions, timeRange, type Visit } from "../src/lib/queue.ts"

test("slots respect capacity, date and the current booking", () => {
  const roster = {
    technicians: [{ id: "T1", name: "A" }],
    slots: [9, 11, 14].map(hour => ({
      visit_id: String(hour), technician_id: "T1", hour, finalized: false, reason: "",
      service_date: hour === 14 ? "2027-01-02" : "2027-01-01",
    })),
  }
  const enabled = (move: boolean) => timeOptions(roster, "9", move).filter(s => !s.disabled).map(s => s.hour)
  assert.deepEqual(enabled(false), [9, 14, 16])
  assert.deepEqual(enabled(true), [14, 16])
  assert.deepEqual(timeOptions(roster, "missing", false), [])
  roster.technicians.push({ id: "T2", name: "B" })
  assert.deepEqual(enabled(true), [11, 14, 16])
})

test("the board covers tomorrow and the next day, across a new year", () => {
  const slot = (visit_id: string, service_date: string) =>
    ({ visit_id, service_date, technician_id: "T1", hour: 9, finalized: false, reason: "" })
  const slots = [slot("moved", "2027-01-01"), slot("kept", "2026-12-31")]
  assert.deepEqual(boardDays(slots), ["2026-12-31", "2027-01-01"])
  assert.deepEqual(boardDays([]), [])
  assert.equal(movedDay(slots, "kept"), "")
  assert.equal(movedDay(slots, "missing"), "")
  assert.equal(movedDay(slots, "moved"), dayLabel("2027-01-01"))
  assert.match(dayLabel("2027-01-01"), /Fri.*1 Jan/)
})

const visits: Visit[] = [
  { id: "V1", customer_id: "A", customer: "Aditi Rao", area: "Jayanagar", appliance: "Fridge", hour: 9, language: null },
  { id: "V2", customer_id: "B", customer: "Binu Rao", area: "BTM", appliance: "Oven", hour: 11, language: "Hindi" },
  { id: "V3", customer_id: "C", customer: "Chitra Rao", area: "JP Nagar", appliance: "Air conditioner", hour: 14, language: "English" },
]

test("search and time filters work together", () => {
  assert.equal(queueView(visits, "  AIR ", "Afternoon").current.id, "V3")
  assert.equal(queueView(visits, "jayanagar", "All").current.customer, "Aditi Rao")
  assert.equal(queueView(visits, "", "Morning").matches.length, 2)
})

test("selection follows the visible list and clears for an empty result", () => {
  assert.equal(queueView(visits, "", "All", "V2").current.id, "V2")
  assert.equal(queueView(visits, "", "Afternoon", "V2").current.id, "V3")
  assert.equal(queueView(visits, "absent", "All", "V2").current, undefined)
})

test("time labels handle a two-hour visit crossing noon", () => {
  assert.equal(timeRange(11), "11 AM – 1 PM")
})
