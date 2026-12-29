import { spawn } from "node:child_process"
import { fileURLToPath } from "node:url"
import { setTimeout as wait } from "node:timers/promises"
import { createServer } from "vite"

const root = fileURLToPath(new URL("../../", import.meta.url))

// Only stop the API process started by this command. Never take over a running API.
export async function startStack({ apiPort = 8000, webPort = 5173 } = {}) {
  const target = "http://127.0.0.1:" + apiPort
  const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3")
  const child = spawn(python, [
    "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", String(apiPort),
  ], { cwd: root, stdio: "inherit", windowsHide: true })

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
      failure = new Error("FastAPI stopped. Check the Python environment and port " + apiPort + ".")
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
    return { server, close }
  } catch (error) {
    await close()
    throw error
  }
}
