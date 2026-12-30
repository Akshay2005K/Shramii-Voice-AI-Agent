import { useEffect, useRef, useState } from "react"
import { AudioLines, Languages, MessageCircle, Phone, RotateCcw, Send, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useCall } from "@/lib/useCall"
import { usePhone } from "@/lib/usePhone"
import { Transcript } from "./Transcript"
import { VoiceControls } from "./VoiceControls"
import { cn } from "@/lib/utils"
import type { Roster } from "@/lib/api"
import { dayLabel, timeLabel, timeOptions, timeRange, type Visit } from "@/lib/queue"

const options = {
  English: ["Confirm", "Cancel", "Reschedule"],
  Hindi: ["पुष्टि करें", "रद्द करें", "समय बदलें"],
}

export function CallSimulator({ visit, roster }: { visit: Visit, roster: Roster }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const log = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [draft, setDraft] = useState("")
  const [open, setOpen] = useState(false)
  const { call, live, pending, error, unavailable, submit } = useCall(visit.id)
  const { phone, error: phoneError, ring } = usePhone(visit.id, roster.demo)
  const complete = call?.step === "cancelled" || call?.step === "done"

  function scrollToReply() {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }

  useEffect(() => {
    if (dialog.current?.open) {
      scrollToReply()
      if (complete) dialog.current.querySelector("button")?.focus()
      else input.current?.focus()
    }
  }, [call, complete, pending])

  if (!call) return <p role="status" className="p-5 text-sm">{unavailable
    ? "Backend unavailable. Retrying..." : "Loading conversation..."}</p>

  const session = call.version > 0
  const latest = call.turns.at(-1)!
  const hindi = call.language === "Hindi"
  const offered = call.step === "time" ? call.offer_hours : []
  const windows = call.step === "time" ? timeOptions(roster, visit.id, call.choice === "reschedule") : []

  async function send(text: string) {
    if (await submit("respond", text)) setDraft("")
  }

  return (
    <div className="m-5 mt-2 space-y-4">
      <div className="rounded-xl bg-indigo-50 p-4 text-sm leading-relaxed">
        <h3 className="mb-2 flex items-center gap-2 font-semibold text-indigo-800">
          <AudioLines size={17} aria-hidden /> {session ? "Latest reply" : "Opening script"}
        </h3>
        <p className="whitespace-pre-line" lang={hindi ? "hi" : "en"}>{latest.text}</p>
      </div>
      <div className="flex items-center gap-2 text-xs text-slate-600">
        <span className={cn("size-2 rounded-full", live ? "bg-emerald-500" : "bg-amber-500")} />
        {live ? "Live updates" : unavailable ? "Reconnecting to server" : "Connecting live updates"}
        {call.provider && <span>· {call.provider}</span>}
        {call.understanding === "fallback" && <span>· AI answer not used, using rules</span>}
      </div>
      {error && !session && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <div className="flex gap-3">
        <Button className="flex-1 py-3" disabled={pending} onClick={async () => {
          if (!session && !(await submit("start"))) return
          dialog.current?.showModal()
          setOpen(true)
          scrollToReply()
          input.current?.focus()
        }}>
          <MessageCircle size={17} aria-hidden />
          {roster.demo ? (complete ? "View text" : session ? "Resume text" : "Text")
            : (complete ? "View transcript" : session ? "Resume visit" : "Open visit")}
        </Button>
        {roster.demo && (
          <Button className="flex-1 py-3" disabled={!phone || !!phone.reason} aria-describedby="phone-note" onClick={ring}>
            <Phone size={17} aria-hidden /> Call
          </Button>
        )}
      </div>
      {roster.demo && (
        <p id="phone-note" role="status" className={cn("text-xs", phone?.status === "failed" ? "text-red-700" : "text-slate-600")}>
          {phoneError || phone?.message || phone?.reason || (phone ? "Call rings the customer's phone." : "Checking the phone program…")}
        </p>
      )}

      <dialog ref={dialog} aria-labelledby="call-title" className="call-dialog" onClose={() => setOpen(false)}>
        <div className="flex max-h-[90dvh] flex-col">
          <header className="flex items-center justify-between bg-[#23204d] px-5 py-4 text-white">
            <div>
              <p className="text-xs text-indigo-200">{roster.demo ? "Call simulation" : "Operator workspace"} · {visit.id}</p>
              <h2 id="call-title" className="text-lg font-semibold">{visit.customer}</h2>
            </div>
            <Button variant="ghost" className="text-white" aria-label="Close simulation" onClick={() => dialog.current?.close()}>
              <X size={19} />
            </Button>
          </header>
          <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-5 py-3 text-sm">
            <Languages size={16} aria-hidden className="text-primary" />
            <span role="status" className="font-medium">
              {call.language ? call.language + " · " + call.source : "Choose a language"}
            </span>
            <Button variant="ghost" className="ml-auto px-2 text-xs" disabled={pending || call.handoff === "Opt-out"} onClick={async () => {
              if (await submit(session ? "restart" : "start")) setDraft("")
            }}><RotateCcw size={14} aria-hidden /> Restart</Button>
          </div>
          {(call.provider || call.understanding === "fallback") && (
            <p className="px-5 py-1 text-xs text-slate-600">
              {call.provider ? `Reply interpreted by ${call.provider}` : "AI answer not used · Using rules"}
            </p>
          )}
          {call.faq_source && <p className="px-5 py-1 text-xs text-indigo-700">Service FAQ · {call.faq_source}</p>}
          {call.decision && <p className="bg-teal-50 px-5 py-2 text-sm text-teal-900">{call.decision}</p>}
          {call.handoff && <p role="status" className="bg-amber-50 px-5 py-2 text-sm text-amber-900">
            Human review · {call.handoff}
          </p>}
          <div ref={log} role="log" aria-label="Conversation" tabIndex={0}
            className="h-[min(40dvh,22rem)] min-h-20 space-y-4 overflow-y-auto bg-slate-50 px-5 py-4">
            <Transcript turns={call.turns} />
          </div>
          {(error || unavailable) && <p role="alert" className="px-4 pt-2 text-sm text-red-700">
            {error || "Backend unavailable. Reconnecting…"}
          </p>}
          {open && session && <VoiceControls call={call} draft={draft} disabled={pending} onDraft={text => {
            setDraft(text)
            input.current?.focus()
          }} />}
          {!session ? (
            <Button className="m-4" disabled={pending} onClick={() => submit("start")}>Start a new call</Button>
          ) : complete ? (
            <p className="border-t border-slate-200 p-5 text-center text-sm text-slate-600">
              {roster.demo ? "Simulation complete · No real booking was changed." : "Conversation saved. No phone call was placed."}
            </p>
          ) : (
            <form className="space-y-3 border-t border-slate-200 p-4" onSubmit={e => {
              e.preventDefault()
              if (draft.trim()) send(draft)
            }}>
              {offered.length > 0 ? (
                <fieldset lang={hindi ? "hi" : "en"} disabled={pending}>
                  <legend className="mb-2 text-xs font-medium text-slate-600">
                    {hindi ? "खाली स्लॉट" : "Free slots"} · {dayLabel(call.offer_date!, call.language)} (IST)
                  </legend>
                  <div className="grid grid-cols-2 gap-2">
                    {offered.map((hour, i) => (
                      <Button key={hour} type="button" variant="ghost" className="border border-indigo-200 px-1 text-xs text-indigo-800"
                        onClick={() => send(String(i + 1))}>{i + 1} · {timeRange(hour)}</Button>
                    ))}
                    <Button type="button" variant="ghost" className="border border-slate-200 px-1 text-xs"
                      onClick={() => send(String(offered.length + 1))}>
                      {offered.length + 1} · {hindi ? "इनमें से कोई नहीं" : "None of these"}
                    </Button>
                  </div>
                </fieldset>
              ) : windows.length > 0 && (
                <fieldset lang={hindi ? "hi" : "en"} disabled={pending}>
                  <legend className="mb-2 text-xs font-medium text-slate-600">
                    {hindi ? "दो घंटे का स्लॉट चुनें (IST)" : "Choose a two-hour slot (IST)"}
                  </legend>
                  {call.suggested_hour != null && (
                    <div className="mb-2 flex flex-wrap gap-2">
                      <Button type="button" className="text-xs" onClick={() => send(hindi ? "हाँ" : "Yes")}>
                        {hindi ? "हाँ" : "Yes"}, {timeRange(call.suggested_hour)}
                      </Button>
                      <Button type="button" variant="ghost" className="text-xs" onClick={() => send(hindi ? "नहीं" : "No")}>
                        {hindi ? "नहीं" : "No thanks"}
                      </Button>
                    </div>
                  )}
                  <div className="grid grid-cols-2 gap-2">
                    {windows.map(({ hour, booked, full, disabled }) => (
                      <Button key={hour} type="button" variant="ghost" disabled={disabled}
                        className="flex-col gap-0.5 border border-indigo-200 px-1 text-xs text-indigo-800 disabled:border-slate-200 disabled:text-slate-600"
                        onClick={() => send(timeLabel(hour))}>
                        {timeRange(hour)}
                        {booked && <span className="text-[11px]">{hindi ? "मौजूदा बुकिंग" : "Current booking"}</span>}
                        {full && <span className="text-[11px]">{hindi ? "भर गया" : "Full"}</span>}
                      </Button>
                    ))}
                  </div>
                </fieldset>
              )}
              {call.step === "menu" && call.language && (
                <div className="flex flex-wrap gap-2" lang={hindi ? "hi" : "en"}>
                  {options[call.language].map((label, i) => (
                    <Button type="button" disabled={pending} variant="ghost" className="border border-slate-200 px-2.5" key={i}
                      onClick={() => send(String(i + 1))}>{i + 1} · {label}</Button>
                  ))}
                </div>
              )}
              <div className="flex items-center gap-2">
                <input ref={input} readOnly={pending} aria-label="Customer reply" autoComplete="off" maxLength={500}
                  className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-2 focus:outline-primary"
                  placeholder={hindi ? "अपना जवाब लिखें…" : "Type a customer reply…"}
                  value={draft} onChange={e => setDraft(e.target.value)} />
                <Button type="submit" aria-label="Send reply" className="size-10" disabled={pending || !draft.trim()}><Send size={17} /></Button>
              </div>
              <div className="flex flex-wrap items-center gap-1 text-xs text-slate-500">
                <span className="mr-1">{call.language ? "Switch anytime" : "Choose"}</span>
                <Button type="button" variant="ghost" disabled={pending}
                  onClick={() => send("[no answer]")}>No answer</Button>
                {(["English", "Hindi"] as const).map(language => (
                  <Button key={language} type="button" variant="ghost" className="bg-indigo-50 px-2 py-1 text-xs text-primary"
                    aria-pressed={language === call.language} disabled={pending || language === call.language}
                    onClick={() => submit("respond", language)}>
                    {language === "Hindi" ? "हिंदी" : "English"}
                  </Button>
                ))}
              </div>
            </form>
          )}
        </div>
      </dialog>
    </div>
  )
}
