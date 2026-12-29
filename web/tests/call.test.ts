import assert from "node:assert/strict"
import test from "node:test"
import { finished, greeting, reply, startCall, type Call } from "../src/lib/call.ts"
import { readLanguage } from "../src/lib/language.ts"

const last = (call: Call) => call.turns.at(-1)!.text

test("a saved booking preference skips language selection", () => {
  assert.match(last(startCall("English")), /Press 1/)
  assert.match(last(startCall("Hindi")), /दबाएँ/)
  assert.equal(startCall("Hindi").source, "Booking")
})

test("a missing preference waits for a clear answer before accepting menu digits", () => {
  const call = startCall()
  assert.match(last(call), /English.*Hindi/)
  assert.match(last(call), /नमस्ते/)
  for (const text of ["1", "OK", "Hindi or English", "BTM Layout", "Not Hindi"]) {
    const uncertain = reply(call, text)
    assert.equal(last(uncertain), greeting)
    assert.equal(uncertain.language, undefined)
    assert.equal(uncertain.choice, undefined)
  }
  assert.equal(reply(call, "hello").language, "English")
  assert.equal(reply(call, "नमस्ते").language, "Hindi")
  assert.equal(reply(call, "Hindi mein baat kijiye").source, "Requested")
})

test("explicit language requests override the language used to ask", () => {
  for (const text of ["हिंदी", "Please speak Hindi", "Hindi mein baat kijiye", "हिन्दी में बात करें"]) {
    assert.deepEqual(readLanguage(text), { language: "Hindi", request: true })
  }
  for (const text of ["English please", "Switch to English", "अंग्रेज़ी में बात कीजिए", "English mein bolo"]) {
    assert.deepEqual(readLanguage(text), { language: "English", request: true })
  }
})

test("switches both ways without overwriting details, choices or conversation history", () => {
  const initial = startCall("English")
  const confirmed = reply(initial, "1")
  const problem = reply(confirmed, "My fridge is leaking")
  const switched = reply(problem, "Hindi mein baat kijiye")
  assert.match(last(switched), /घर/)
  assert.equal(switched.step, "landmark")
  assert.equal(switched.choice, "confirm")
  assert.deepEqual(switched.details, { problem: "My fridge is leaking" })
  assert.equal(switched.turns.length, 7)
  const landmark = reply(switched, "मेट्रो स्टेशन के पास")
  const time = reply(landmark, "English")
  assert.match(last(time), /time slot/)
  const complete = reply(time, "After 3 PM")
  assert.deepEqual(complete.details, {
    problem: "My fridge is leaking", landmark: "मेट्रो स्टेशन के पास", time: "After 3 PM",
  })
  assert.ok(finished(complete))
  assert.equal(reply(complete, "Hindi"), complete)
  assert.equal(initial.turns.length, 1)
})

test("free replies switch the next question while retaining the current answer", () => {
  for (const text of ["मेरा एसी काम नहीं कर रहा है", "Mera AC cooling nahi kar raha hai"]) {
    const problem = reply(reply(startCall("English"), "3"), text)
    assert.equal(problem.language, "Hindi")
    assert.equal(problem.choice, "reschedule")
    assert.equal(problem.source, "Detected")
    assert.equal(problem.details.problem, text)
    assert.match(last(problem), /घर/)
    const landmark = reply(problem, "Near the metro station")
    assert.equal(landmark.language, "English")
    assert.match(last(landmark), /time slot/)
  }
})

test("ambiguous names and numbers retain the active language", () => {
  const start = startCall("Hindi")
  assert.equal(reply(start, "  "), start)
  const retry = reply(start, "7")
  assert.equal(retry.choice, undefined)
  assert.equal(last(retry), last(start))
  const problem = reply(reply(retry, "१"), "AC")
  const landmark = reply(problem, "Jayanagar Metro")
  assert.equal(landmark.language, "Hindi")
  assert.equal(reply(landmark, "10–12").language, "Hindi")
  assert.equal(reply(start, "२").step, "cancelled")
})
