import assert from "node:assert/strict"
import test from "node:test"
import { once } from "node:events"
import { startStack } from "../scripts/stack.mjs"
import { simulatorApi } from "../src/lib/api.ts"

test("Vite proxies the React client's REST and WebSocket traffic to FastAPI", { timeout: 60000 }, async t => {
  const { server, close } = await startStack({ apiPort: 18007, webPort: 15173 })
  t.after(close)
  const origin = server.resolvedUrls.local[0]
  const api = simulatorApi(origin)
  const visits = await api.visits()
  assert.equal(visits.length, 10)
  const id = visits[0].id
  const socket = api.watch(id)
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
    assert.equal(snapshots[0].version, 0)
    const start = await api.start(id)
    const chosen = await api.respond(start, "Hindi mein baat kijiye")
    assert.equal(chosen.language, "Hindi")
    await assert.rejects(api.respond(start, "1"), { status: 409 })
    const cancelled = await api.respond(chosen, "2")
    assert.equal(cancelled.step, "cancelled")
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
  } finally {
    if (socket.readyState === WebSocket.OPEN) {
      const closed = once(socket, "close", { signal: AbortSignal.timeout(3000) })
      socket.close()
      await closed
    }
  }
})
