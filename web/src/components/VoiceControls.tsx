import { useEffect, useRef, useState } from "react"
import { Mic, Square, Volume2, VolumeX } from "lucide-react"
import { Button } from "@/components/ui/button"
import type { Call } from "@/lib/api"

type Recognition = {
  lang: string
  start(): void
  abort(): void
  onresult: (event: { results: SpeechRecognitionResultList }) => void
  onerror: (event: { error: string }) => void
  onend: () => void
}
type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognition
  webkitSpeechRecognition?: new () => Recognition
}

const browser = window as SpeechWindow
const Recognizer = browser.SpeechRecognition ?? browser.webkitSpeechRecognition
const output = window.speechSynthesis

function spokenChoice(text: string) {
  const word = text.toLowerCase().replace(/[.!।]+$/, "").trim()
  return new Map([["one", "1"], ["two", "2"], ["three", "3"],
    ["एक", "1"], ["दो", "2"], ["तीन", "3"]]).get(word)
}

type Props = {
  call: Call
  disabled: boolean
  onDraft: (text: string) => void
}

export function VoiceControls({ call, disabled, onDraft }: Props) {
  const mic = useRef<Recognition | null>(null)
  const current = useRef<SpeechSynthesisUtterance | null>(null)
  const [listening, setListening] = useState(false)
  const [readAloud, setReadAloud] = useState(false)
  const [notice, setNotice] = useState("")
  const locale = call.language === "Hindi" ? "hi-IN" : "en-IN"
  const reply = call.turns.at(-1)?.text ?? ""
  const finished = call.step === "done" || call.step === "cancelled"

  function silence() {
    if (current.current) {
      current.current = null
      output.cancel()
    }
  }

  function abort() {
    const active = mic.current
    mic.current = null
    active?.abort()
  }

  // A remote turn or restart invalidates the pending recording.
  useEffect(() => {
    setListening(false)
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

  function dictate() {
    if (!Recognizer || mic.current) return
    silence()
    setNotice("")
    try {
      const active = new Recognizer()
      active.lang = locale
      mic.current = active
      active.onresult = event => {
        if (mic.current !== active) return
        const text = event.results[0]?.[0]?.transcript.trim()
        if (!text) return
        if (text.length > 500) setNotice("Reply too long. Please record a shorter answer.")
        else {
          const digit = call.step === "menu" ? spokenChoice(text) : undefined
          onDraft(digit ?? text)
          setNotice("Review your reply and press Send.")
        }
        abort()
        setListening(false)
      }
      active.onerror = event => {
        if (mic.current !== active) return
        setNotice(event.error === "not-allowed" || event.error === "service-not-allowed"
          ? "Microphone blocked. Allow access or type a reply."
          : "Could not hear a reply. Try again or type instead.")
        mic.current = null
        setListening(false)
      }
      active.onend = () => {
        if (mic.current === active) {
          mic.current = null
          setListening(false)
        }
      }
      setListening(true)
      active.start()
    } catch {
      mic.current = null
      setListening(false)
      setNotice("Microphone unavailable. Type a reply instead.")
    }
  }

  return (
    <div className="border-t border-slate-200 px-4 py-2 text-xs text-slate-600">
      <div className="flex flex-wrap gap-2">
        {!finished && <Button type="button" variant="ghost" className="bg-indigo-50 px-2 text-xs text-primary"
          disabled={disabled || !Recognizer} aria-pressed={listening}
          onClick={() => {
            if (!listening) return dictate()
            abort()
            setListening(false)
          }}>
          {listening ? <Square size={14} /> : <Mic size={15} />}
          {listening ? "Stop listening" : "Dictate · " + locale}
        </Button>}
        <Button type="button" variant="ghost" className="px-2 text-xs" aria-pressed={readAloud}
          disabled={!output || listening} onClick={() => setReadAloud(value => !value)}>
          {readAloud ? <VolumeX size={15} /> : <Volume2 size={15} />}
          {readAloud ? "Mute replies" : "Read replies aloud"}
        </Button>
      </div>
      <p role="status" className="mt-1">
        {notice || (listening ? "Listening…" : !finished && (!Recognizer
          ? "Dictation unavailable in this browser. Type your reply."
          : "Use mock details. Your browser may process speech online."))}
      </p>
    </div>
  )
}
