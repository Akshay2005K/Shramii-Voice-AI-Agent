import assert from "node:assert/strict"
import test from "node:test"
import { queueView, timeRange, visits } from "../src/lib/queue.ts"

test("tomorrow has ten distinct visits in chronological order", () => {
  assert.equal(visits.length, 10)
  assert.equal(new Set(visits.map(v => v.id)).size, 10)
  assert.deepEqual(visits, [...visits].sort((a, b) => a.hour - b.hour))
})

test("search and time filters work together", () => {
  assert.equal(queueView(visits, "  AIR ", "Afternoon").current.id, "SR-1010")
  assert.equal(queueView(visits, "jayanagar", "All").current.customer, "Aditi Rao")
  assert.equal(queueView(visits, "", "Morning").matches.length, 6)
})

test("selection follows the visible list and clears for an empty result", () => {
  assert.equal(queueView(visits, "", "All", "SR-1005").current.id, "SR-1005")
  assert.equal(queueView(visits, "", "Afternoon", "SR-1005").current.id, "SR-1007")
  assert.equal(queueView(visits, "absent", "All", "SR-1005").current, undefined)
})

test("time labels handle a two-hour visit crossing noon", () => {
  assert.equal(timeRange(11), "11 AM – 1 PM")
})
