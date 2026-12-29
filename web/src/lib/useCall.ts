import { useEffect, useRef, useState } from "react"
import { ApiError, simulatorApi, type Call } from "./api"

const api = simulatorApi(window.location.origin)

export function useCall(visitId: string) {
  const [call, setCall] = useState<Call>()
  const [live, setLive] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState("")
  const [unavailable, setUnavailable] = useState(false)
  const busy = useRef(false)

  function accept(next: Call) {
    setCall(previous => !previous || next.version >= previous.version ? next : previous)
    setUnavailable(false)
  }

  useEffect(() => {
    let closed = false
    let socket: WebSocket | undefined
    let retry: number
    let delay = 1000

    // REST keeps the simulation usable when a proxy blocks WebSocket upgrades.
    async function refresh() {
      try {
        const next = await api.read(visitId)
        if (!closed && socket?.readyState !== WebSocket.OPEN) accept(next)
      } catch {
        if (!closed && socket?.readyState !== WebSocket.OPEN) setUnavailable(true)
      }
    }

    function connect() {
      socket = api.watch(visitId)
      let first = true
      socket.onmessage = event => {
        if (closed) return
        const next: Call = JSON.parse(event.data)
        // The first server snapshot also handles a server restart (version zero).
        if (first) setCall(next)
        else accept(next)
        first = false
        delay = 1000
        setUnavailable(false)
        setLive(true)
      }
      socket.onclose = () => {
        if (closed) return
        setLive(false)
        void refresh()
        retry = window.setTimeout(connect, delay)
        delay = Math.min(delay * 2, 10000)
      }
    }

    // StrictMode immediately cleans up its first effect. Let that happen
    // before starting an HTTP upgrade or issuing a duplicate REST read.
    retry = window.setTimeout(() => {
      connect()
      void refresh()
    }, 0)
    return () => {
      closed = true
      window.clearTimeout(retry)
      if (!socket) return
      socket.onmessage = null
      socket.onclose = null
      // Switching visits during an upgrade must not abort Vite's handshake.
      const previous = socket
      if (previous.readyState === WebSocket.CONNECTING) {
        previous.onopen = () => previous.close(1000)
      } else if (previous.readyState === WebSocket.OPEN) {
        previous.close(1000)
      }
    }
  }, [visitId])

  async function submit(action: "start" | "restart" | "respond", text = "") {
    if (busy.current || !call) return false
    busy.current = true
    setPending(true)
    setError("")
    try {
      const next = action === "respond"
        ? await api.respond(call, text)
        : await api.start(visitId, action === "restart" ? call.version : undefined)
      accept(next)
      return true
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update this call.")
      if (err instanceof ApiError && err.status === 409) {
        try {
          setCall(await api.read(visitId))
        } catch {
          setUnavailable(true)
        }
      }
      return false
    } finally {
      busy.current = false
      setPending(false)
    }
  }

  return { call, live, pending, error, unavailable, submit }
}
