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

function awaitingTime() {
  const confirmed = reply(startCall("Hindi", "Jayanagar"), "1")
  const problem = reply(confirmed, "Meri washing machine se paani aa raha hai")
  return reply(problem, "kalikambha devi ke sannidhi hai")
}

test("the customer's Hinglish address question does not complete the time step", () => {
  const before = awaitingTime()
  const question = "mere address tumko patha hai kya?"
  const after = reply(before, question)
  assert.equal(after.step, "time")
  assert.equal(after.choice, "confirm")
  assert.deepEqual(after.details, before.details)
  assert.equal(after.turns.at(-2)?.text, question)
  assert.match(last(after), /Jayanagar/)
  assert.match(last(after), /kalikambha devi ke sannidhi hai/)
  assert.match(last(after), /पूरा पता/)
  assert.match(last(after), /किस समय/)
  assert.equal(finished(after), false)
  const completed = reply(after, "कल सुबह दस बजे")
  assert.equal(completed.details.time, "कल सुबह दस बजे")
  assert.ok(finished(completed))
})

test("address questions use only known details and return to the pending question", () => {
  const problem = reply(startCall("English"), "3")
  const answer = reply(problem, "Do you know my address")
  assert.equal(answer.step, "problem")
  assert.match(last(answer), /full address/)
  assert.doesNotMatch(last(answer), /undefined|Jayanagar/)
  assert.match(last(answer), /appliance/)
  const landmark = reply(answer, "Fridge is leaking")
  const switched = reply(landmark, "क्या आपको मेरा पता मालूम है")
  assert.equal(switched.language, "Hindi")
  assert.equal(switched.step, "landmark")
  assert.match(last(switched), /मशहूर जगह/)
  assert.deepEqual(switched.details, { problem: "Fridge is leaking" })
  assert.equal(reply(switched, "Do you know my address?").language, "English")
})

test("questions, vague replies and invalid times never count as a preferred slot", () => {
  const before = awaitingTime()
  for (const text of ["Do you have a slot at 4 PM?", "How much will it cost", "ok",
    "maybe after lunch", "tomorrow", "near gate 3", "25:90", "99 PM", "सुबह", "nahi pata"]) {
    const after = reply(before, text)
    assert.equal(after.step, "time", text)
    assert.equal(after.details.time, undefined, text)
  }
  for (const text of ["10 AM to 12 PM", "3pm", "14:30", "10–12", "shaam 4 baje", "११ बजे", "सुबह ९ से ११ बजे"]) {
    const after = reply(before, text)
    assert.equal(after.step, "done", text)
    assert.equal(after.details.time, text)
  }
})
