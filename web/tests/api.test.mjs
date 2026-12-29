import assert from "node:assert/strict"
import test from "node:test"
import { EventEmitter, once } from "node:events"
import { createServer } from "node:http"
import { startStack } from "../scripts/stack.mjs"
import { simulatorApi, subscribeRoster } from "../src/lib/api.ts"

process.env.SHRAMII_STORAGE = "memory"
process.env.GROQ_API_KEY = ""

test("an existing healthy API is left alone and the UI uses its own backend", { timeout: 60000 }, async t => {
  let hits = 0
  const existing = createServer((_, res) => {
    hits++
    res.end('{"status":"ok"}')
  })
  existing.listen(0, "127.0.0.1")
  await once(existing, "listening")
  t.after(() => existing.close())
  const apiPort = existing.address().port
  const { server, close, target } = await startStack({ apiPort, webPort: 15174 })
  try {
    assert.notEqual(target, "http://127.0.0.1:" + apiPort)
    assert.equal((await simulatorApi(server.resolvedUrls.local[0]).visits()).length, 10)
    assert.equal(hits, 0)
  } finally {
    await close()
  }
  assert.ok(existing.listening)
})

test("Vite proxies the React client's REST and WebSocket traffic to FastAPI", { timeout: 60000 }, async t => {
  const { server, close } = await startStack({ apiPort: 18007, webPort: 15173 })
  t.after(close)
  const origin = server.resolvedUrls.local[0]
  const api = simulatorApi(origin)
  const visits = await api.visits()
  assert.equal(visits.length, 10)
  const id = visits[0].id
  const socket = api.watch(id)
  const dashboard = new EventEmitter()
  const nextRoster = () => once(dashboard, "update", { signal: AbortSignal.timeout(6000) })
  let reads = 0
  let channel
  const initial = nextRoster()
  const unsubscribe = subscribeRoster({
    watchRoster: () => (channel = api.watchRoster()),
    roster: () => { reads++; return api.roster() },
  }, data => dashboard.emit("update", data), () => {})
  const snapshots = []
  const ready = new Promise((resolve, reject) => {
    socket.addEventListener("message", event => {
      snapshots.push(JSON.parse(event.data))
      if (snapshots.length === 1) resolve()
    })
    socket.addEventListener("error", () => reject(new Error("WebSocket failed")))
  })
  try {
    await ready
    assert.equal((await initial)[0].waiting.length, 4)
    assert.equal(snapshots[0].version, 0)
    const start = await api.start(id)
    const chosen = await api.respond(start, "Hindi mein baat kijiye")
    assert.equal(chosen.language, "Hindi")
    await assert.rejects(api.respond(start, "1"), { status: 409 })
    assert.equal(reads, 1)
    const changed = nextRoster()
    const cancelled = await api.respond(chosen, "2")
    assert.equal(cancelled.step, "cancelled")
    const [roster] = await changed
    assert.equal(roster.waiting.length, 3)
    assert.equal(roster.slots.length, 10)
    assert.ok(roster.slots.some(slot => slot.visit_id === "SR-2001" && !slot.finalized))
    assert.ok(roster.visits.some(visit => visit.id === "SR-2001"))
    assert.deepEqual(await api.read(id), cancelled)
    const restart = await api.start(id, cancelled.version)
    assert.equal(restart.language, null)
    assert.equal(restart.turns.length, 1)
    if (snapshots.at(-1).version !== restart.version) {
      await new Promise(resolve => socket.addEventListener("message", event => {
        if (JSON.parse(event.data).version === restart.version) resolve()
      }))
    }
    assert.deepEqual(snapshots.at(-1), restart)
    const restored = nextRoster()
    channel.close()
    assert.deepEqual((await restored)[0], roster)
    assert.equal(reads, 3)
  } finally {
    unsubscribe()
    if (socket.readyState === WebSocket.OPEN) {
      const closed = once(socket, "close", { signal: AbortSignal.timeout(3000) })
      socket.close()
      await closed
    }
  }
})
