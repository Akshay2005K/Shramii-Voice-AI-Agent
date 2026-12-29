import { spawn } from "node:child_process"
import { createInterface } from "node:readline"
import { fileURLToPath } from "node:url"
import { setTimeout as wait } from "node:timers/promises"
import { createServer } from "vite"

const root = fileURLToPath(new URL("../../", import.meta.url))

// Only stop the API process started by this command. Never take over a running API.
export async function startStack({ apiPort = 8000, webPort = 5173 } = {}) {
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3")
  const child = spawn(python, ["-m", "backend.dev", String(apiPort)], {
    cwd: root, stdio: ["ignore", "pipe", "inherit"], windowsHide: true,
  })
  let target
  createInterface({ input: child.stdout }).on("line", line => {
    const match = line.match(/^SHRAMII_PORT=(\d+)$/)
    if (!match || target) return console.log(line)
    const port = Number(match[1])
    if (port !== apiPort) console.log("API port " + apiPort + " is busy. Using " + port + " instead.")
    target = "http://127.0.0.1:" + port
  })

  let server
  let failure
  let closing = false
  async function close() {
    if (closing) return
    closing = true
    if (child.exitCode === null && !child.killed) child.kill()
    await server?.close()
  }
  child.on("error", err => { failure = err })
  child.on("exit", () => {
    if (!closing) {
      failure = new Error("FastAPI stopped. Check the Python environment and startup logs.")
      if (server) {
        console.error(failure.message)
        process.exitCode = 1
        void close()
      }
    }
  })
  try {
    const deadline = Date.now() + 30000
    while (true) {
      if (failure) throw failure
      if (Date.now() > deadline) throw new Error("Timed out waiting for FastAPI.")
      if (!target) {
        await wait(100)
        continue
      }
      try {
        const health = await fetch(target + "/api/health", { signal: AbortSignal.timeout(1000) })
        if (health.ok && (await health.json()).status === "ok") break
      } catch {
        // The API may still be importing its dependencies.
      }
      await wait(200)
    }
    server = await createServer({
      root: fileURLToPath(new URL("../", import.meta.url)),
      server: {
        port: webPort, strictPort: webPort !== 5173,
        proxy: { "/api": { target, ws: true } },
      },
    })
    if (failure) throw failure
    await server.listen()
    return { server, close, target }
  } catch (error) {
    await close()
    throw error
  }
}
