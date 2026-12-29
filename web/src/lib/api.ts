import type { Visit } from "./queue.ts"

export type Language = "Hindi" | "English"
export type Call = {
  visit_id: string
  version: number
  language: Language | null
  source: "Booking" | "Awaiting choice" | "Requested" | "Detected"
  step: "menu" | "problem" | "landmark" | "time" | "cancelled" | "done"
  choice: "confirm" | "cancel" | "reschedule" | null
  details: Partial<Record<"problem" | "landmark" | "time", string>>
  turns: { role: "customer" | "agent", text: string, language: Language | null }[]
  handoff: string | null
  understanding: "rules" | "model" | "fallback"
  provider: string | null
  clarification_count: number
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function simulatorApi(origin: string) {
  async function request<T>(path: string, body?: object): Promise<T> {
    const url = new URL("/api/" + path, origin)
    try {
      const response = await fetch(url, {
        method: body ? "POST" : "GET",
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
        // Allow Groq (7s) and a database write.
        signal: AbortSignal.timeout(path === "calls/respond" ? 12000 : 8000),
        cache: "no-store",
      })
      const data = await response.json()
      if (!response.ok) throw new ApiError(response.status, data.detail || "Request failed.")
      return data
    } catch (error) {
      if (error instanceof ApiError) throw error
      throw new ApiError(0, "Cannot reach FastAPI. Check that the backend is running.")
    }
  }

  return {
    visits: () => request<Visit[]>("visits"),
    read: (id: string) => request<Call>("calls/" + encodeURIComponent(id)),
    start: (visit_id: string, restart_version?: number) =>
      request<Call>("calls/start", { visit_id, restart_version }),
    respond: (call: Call, text: string) =>
      request<Call>("calls/respond", { visit_id: call.visit_id, version: call.version, text }),
    watch: (id: string) => {
      const url = new URL("/api/ws/calls/" + encodeURIComponent(id), origin)
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
      return new WebSocket(url)
    },
  }
}
