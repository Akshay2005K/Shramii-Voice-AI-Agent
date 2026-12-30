import { useEffect, useRef, useState } from "react"
import { Mic, Volume2, VolumeX } from "lucide-react"
import { Button } from "@/components/ui/button"
import type { Call } from "@/lib/api"
import { recordReply } from "@/lib/recording"
import { landmarkOptions } from "@/lib/speech"
const output = window.speechSynthesis

function spokenChoice(text: string) {
  const word = text.toLowerCase().replace(/[.!।]+$/, "").trim()
  return new Map([["one", "1"], ["two", "2"], ["three", "3"],
    ["एक", "1"], ["दो", "2"], ["तीन", "3"]]).get(word)
}

type Props = {
  call: Call
  draft: string
  disabled: boolean
  onDraft: (text: string) => void
}

export function VoiceControls({ call, draft, disabled, onDraft }: Props) {
  const recorder = useRef<ReturnType<typeof recordReply> | null>(null)
  const [recording, setRecording] = useState<"idle" | "starting" | "recording" | "uploading">("idle")
  const current = useRef<SpeechSynthesisUtterance | null>(null)
  const [readAloud, setReadAloud] = useState(false)
  const [notice, setNotice] = useState("")
  const [choices, setChoices] = useState<{ original: string, options: string[] }>()
  const locale = call.language === "Hindi" ? "hi-IN" : "en-IN"
  const reply = call.turns.at(-1)?.text ?? ""
  const finished = call.step === "done" || call.step === "cancelled"

  const canRecord = typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia

  function silence() {
    if (current.current) {
      current.current = null
      output.cancel()
    }
  }

  function abort() {
    recorder.current?.cancel()
    recorder.current = null
  }

  // A remote turn or restart invalidates the pending recording.
  useEffect(() => {
    setChoices(undefined)
    setRecording("idle")
    setNotice("")
    if (readAloud && !disabled && reply) {
      for (const line of reply.split("\n").filter(Boolean)) {
        const utterance = new SpeechSynthesisUtterance(line)
        utterance.lang = !call.language && /[\u0900-\u097f]/.test(line) ? "hi-IN" : locale
        utterance.onerror = event => {
          if (event.error !== "canceled" && event.error !== "interrupted")
            setNotice("Playback unavailable. Check installed speech languages.")
        }
        current.current = utterance
        output.speak(utterance)
      }
    }
    return () => { abort(); silence() }
  }, [readAloud, disabled, call.version, call.language, locale, reply])

  function accept(text: string) {
    if (!text || text.length > 500) return setNotice("Please record a short reply.")
    const digit = call.step === "menu" ? spokenChoice(text) : undefined
    if (call.step === "landmark") setChoices({ original: text, options: landmarkOptions(text) })
    onDraft(digit ?? text)
    setNotice("Review your reply and press Send.")
  }

  function record() {
    silence()
    setChoices(undefined)
    setRecording("starting")
    setNotice("Opening microphone. Wait for Speak now.")
    recorder.current = recordReply(locale === "hi-IN" ? "hi" : "en", call.step, text => {
      setRecording("idle")
      accept(text)
    }, error => {
      setRecording("idle")
      setNotice(error)
    }, () => {
      setRecording("uploading")
      setNotice("Transcribing with Groq…")
    }, () => {
      setRecording("recording")
      setNotice("Speak now. Finish to send audio to Groq, or cancel. Auto-send after 20 seconds.")
    })
  }

  return (
    <div className="border-t border-slate-200 px-4 py-2 text-xs text-slate-600">
      <div className="flex flex-wrap gap-1">
        {recording !== "idle" ? <>
          {recording === "recording" && <Button type="button" onClick={() => recorder.current?.finish()}>
            Finish & transcribe
          </Button>}
          <Button type="button" variant="ghost" onClick={() => {
            abort()
            setRecording("idle")
            setNotice("")
          }}>Cancel</Button>
        </> : <>
        {!finished && canRecord && (
          <Button type="button" disabled={disabled} onClick={record} className="px-2 text-xs">
            <Mic size={15} />Record with Groq
          </Button>
        )}
        <Button type="button" variant="ghost" className="px-2 text-xs" aria-pressed={readAloud}
          disabled={!output} onClick={() => setReadAloud(value => !value)}>
          {readAloud ? <VolumeX size={15} /> : <Volume2 size={15} />}
          {readAloud ? "Mute replies" : "Read replies aloud"}
        </Button>
        </>}
      </div>
      {choices && draft === choices.original && choices.options.length > 0 &&
        <div className="mt-2 flex flex-wrap items-center gap-1" aria-label="Landmark alternatives">
          <span>Did you mean?</span>
          {choices.options.map(text => (
            <Button type="button" variant="ghost" key={text} disabled={disabled}
              className="max-w-full whitespace-normal break-words bg-indigo-50 px-2 py-1 text-xs text-primary"
              onClick={() => { setChoices(undefined); onDraft(text) }}>{text}</Button>
          ))}
        </div>}
      <p role="status" className="mt-1">
        {notice || (!finished && (canRecord
          ? "Use mock details. Audio goes to Groq on Finish or after 20 seconds."
          : "Recording unavailable. Type your reply."))}
      </p>
    </div>
  )
}
