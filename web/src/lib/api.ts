import type { Visit } from "./queue.ts"

export type Language = "Hindi" | "English"
export type Slot = {
  visit_id: string
  hour: number
  technician_id: string
  service_date: string
  finalized: boolean
  reason: string
}
export type Review = {
  visit_id: string
  reason: string
  owner_id: string | null
  revision: number
  opened_at: string
}
export type ReviewAction = "claimed" | "released" | "resolved"
export type ReviewEvent = {
  id: number
  actor: string
  action: ReviewAction | "opened" | "booking_updated"
  reason: string
  note: string | null
  recorded_at: string
}
export type Roster = {
  visits: Visit[]
  slots: Slot[]
  technicians: { id: string, name: string }[]
  waiting: { position: number, customer: string, appliance: string }[]
  reviews: Review[]
  operator: string
  demo: boolean
}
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
  decision: string | null
  faq_source: string | null
  understanding: "rules" | "model" | "fallback"
  provider: string | null
  clarification_count: number
  suggested_hour?: number | null
  /** The free slots last offered, and their day. The numbers match the keys: 1 is the first. */
  offer_hours: number[]
  offer_date: string | null
}

/** `reason` says why Call is disabled. `status` and `message` describe this visit's latest phone call. */
export type PhoneState = {
  reason: string
  status: "" | "waiting" | "ringing" | "answered" | "ended" | "no_answer" | "failed"
  message: string
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function simulatorApi(origin: string) {
  function watch(path: string) {
    const url = new URL("/api/ws/" + path, origin)
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:"
    return new WebSocket(url)
  }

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
    async roster(): Promise<Roster> {
      const [visits, slots, technicians, waiting, queue] = await Promise.all([
        request<Visit[]>("visits"), request<Slot[]>("schedule"),
        request<Roster["technicians"]>("technicians"), request<Roster["waiting"]>("waitlist"),
        request<Pick<Roster, "operator" | "reviews" | "demo">>("reviews"),
      ])
      return { visits, slots, technicians, waiting, ...queue }
    },
    history: (id: string) => request<ReviewEvent[]>("reviews/" + encodeURIComponent(id)),
    change: (review: Review, action: ReviewAction, note: string) =>
      request("reviews", { visit_id: review.visit_id, revision: review.revision, action, note }),
    visits: () => request<Visit[]>("visits"),
    read: (id: string) => request<Call>("calls/" + encodeURIComponent(id)),
    start: (visit_id: string, restart_version?: number) =>
      request<Call>("calls/start", { visit_id, restart_version }),
    respond: (call: Call, text: string) =>
      request<Call>("calls/respond", { visit_id: call.visit_id, version: call.version, text }),
    phone: (id: string) => request<PhoneState>("phone/" + encodeURIComponent(id)),
    ring: (visit_id: string) => request<PhoneState>("phone/call", { visit_id }),
    watch: (id: string) => watch("calls/" + encodeURIComponent(id)),
    watchRoster: () => watch("roster"),
  }
}

export function subscribeRoster(
  api: Pick<ReturnType<typeof simulatorApi>, "watchRoster" | "roster">,
  update: (data: Roster) => void,
  report: (message: string) => void,
) {
  let socket: WebSocket | undefined
  let disposed = false
  let loading = false
  let dirty = false
  let attempted = false
  let delay = 1000
  const offline = "Live updates disconnected. Reconnecting…"

  async function refresh() {
    attempted = true
    // A change during a read needs one more pass, never overlapping reads.
    if (loading) {
      dirty = true
      return
    }
    loading = true
    do {
      dirty = false
      try {
        const data = await api.roster()
        if (!disposed && !dirty) {
          update(data)
          report(socket?.readyState === WebSocket.OPEN ? "" : offline)
        }
      } catch (err) {
        if (!disposed) report(err instanceof Error ? err.message : "Refresh failed")
      }
    } while (!disposed && dirty)
    loading = false
  }

  function connect() {
    socket = api.watchRoster()
    socket.onmessage = event => {
      if (JSON.parse(event.data).type !== "roster.refresh") return
      delay = 1000
      void refresh()
    }
    socket.onclose = () => {
      if (disposed) return
      report(offline)
      // Allow one initial read even when a proxy blocks upgrades.
      if (!attempted) void refresh()
      timer = setTimeout(connect, delay)
      delay = Math.min(delay * 2, 30000)
    }
  }

  // Defer the upgrade until after React StrictMode's initial cleanup.
  let timer = setTimeout(connect, 0)
  return () => {
    disposed = true
    clearTimeout(timer)
    if (!socket) return
    const previous = socket
    previous.onmessage = previous.onclose = null
    if (previous.readyState === WebSocket.CONNECTING) {
      previous.onopen = () => previous.close(1000)
    } else if (previous.readyState === WebSocket.OPEN) previous.close(1000)
  }
}
