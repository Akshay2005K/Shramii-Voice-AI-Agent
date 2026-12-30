import { useEffect, useRef, useState } from "react"
import { simulatorApi, type PhoneState } from "./api"

const api = simulatorApi(window.location.origin)

/** Poll while the visit is open, so the button follows the phone program starting, stopping and ringing. */
export function usePhone(visitId: string, enabled: boolean) {
  const [phone, setPhone] = useState<PhoneState>()
  const [error, setError] = useState("")
  const asked = useRef(0)

  useEffect(() => {
    if (!enabled) return
    let closed = false
    let timer: number
    async function poll() {
      const turn = ++asked.current
      const next = await api.phone(visitId).catch(() => undefined)
      if (closed) return
      // A slow answer must not overwrite the result of a click.
      if (turn === asked.current) setPhone(next)
      timer = window.setTimeout(poll, 2000)
    }
    void poll()
    return () => {
      closed = true
      window.clearTimeout(timer)
    }
  }, [visitId, enabled])

  async function ring() {
    asked.current++
    setError("")
    setPhone(previous => previous && { ...previous, reason: "Starting the call…" })
    try {
      setPhone(await api.ring(visitId))
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start the call.")
    }
  }

  return { phone, error, ring }
}
