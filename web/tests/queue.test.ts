import assert from "node:assert/strict"
import test from "node:test"
import { queueView, timeRange, type Visit } from "../src/lib/queue.ts"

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
