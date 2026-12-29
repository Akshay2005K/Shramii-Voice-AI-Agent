import { useEffect, useRef, useState } from "react"
import { AudioLines, Languages, MessageCircle, RotateCcw, Send, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { finished, options, reply, startCall, type Call } from "@/lib/call"
import { cn } from "@/lib/utils"
import type { Visit } from "@/lib/queue"

type Props = { visit: Visit, session?: Call, onChange: (call: Call) => void }

export function CallSimulator({ visit, session, onChange }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const log = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [draft, setDraft] = useState("")
  const call = session ?? startCall(visit.language, visit.area)
  const complete = finished(call)
  const latest = call.turns.at(-1)!
  const hindi = call.language === "Hindi"

  function scrollToReply() {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }

  useEffect(() => {
    if (dialog.current?.open) {
      scrollToReply()
      if (complete) dialog.current.querySelector("button")?.focus()
      else input.current?.focus()
    }
  }, [session, complete])

  function send(text: string) {
    onChange(reply(call, text))
    setDraft("")
  }

  return (
    <div className="m-5 mt-2 space-y-4">
      <div className="rounded-xl bg-indigo-50 p-4 text-sm leading-relaxed">
        <h3 className="mb-2 flex items-center gap-2 font-semibold text-indigo-800">
          <AudioLines size={17} aria-hidden /> {session ? "Latest reply" : "Opening script"}
        </h3>
        <p className="whitespace-pre-line" lang={hindi ? "hi" : "en"}>{latest.text}</p>
      </div>
      <Button className="w-full py-3" onClick={() => {
        dialog.current?.showModal()
        scrollToReply()
        input.current?.focus()
      }}>
        <MessageCircle size={17} aria-hidden />
        {complete ? "Review simulation" : session ? "Resume simulation" : "Simulate call"}
      </Button>

      <dialog ref={dialog} aria-labelledby="call-title" className="call-dialog">
        <div className="flex max-h-[90dvh] flex-col">
          <header className="flex items-center justify-between bg-[#23204d] px-5 py-4 text-white">
            <div>
              <p className="text-xs text-indigo-200">Text simulation · {visit.id}</p>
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
            <Button variant="ghost" className="ml-auto px-2 text-xs" onClick={() => {
              setDraft("")
              onChange(startCall(visit.language, visit.area))
            }}><RotateCcw size={14} aria-hidden /> Restart</Button>
          </div>
          <div ref={log} role="log" aria-label="Conversation" tabIndex={0}
            className="h-[min(40dvh,22rem)] min-h-20 space-y-4 overflow-y-auto bg-slate-50 px-5 py-4">
            {call.turns.map((turn, i) => (
              <div key={i} className={cn("w-fit max-w-[90%]", turn.role === "customer" && "ml-auto")}>
                <p className={cn("mb-1 text-xs font-medium text-slate-500", turn.role === "customer" && "text-right")}>
                  {turn.role === "customer" ? "Customer" : "Shramii"}
                </p>
                <div lang={turn.language === "Hindi" ? "hi" : "en"}
                  className={cn("rounded-xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-line wrap-anywhere",
                    turn.role === "agent" ? "rounded-tl-sm border border-slate-200 bg-white" : "rounded-tr-sm bg-primary text-white")}>
                  {turn.text}
                </div>
              </div>
            ))}
          </div>
          {complete ? (
            <p className="border-t border-slate-200 p-5 text-center text-sm text-slate-600">
              Simulation complete · No real booking was changed.
            </p>
          ) : (
            <form className="space-y-3 border-t border-slate-200 p-4" onSubmit={e => {
              e.preventDefault()
              if (draft.trim()) send(draft)
            }}>
              {call.step === "menu" && call.language && (
                <div className="flex flex-wrap gap-2" lang={hindi ? "hi" : "en"}>
                  {options[call.language].map((label, i) => (
                    <Button type="button" variant="ghost" className="border border-slate-200 px-2.5" key={i}
                      onClick={() => send(String(i + 1))}>{i + 1} · {label}</Button>
                  ))}
                </div>
              )}
              <div className="flex items-center gap-2">
                <input ref={input} aria-label="Customer reply" autoComplete="off" maxLength={500}
                  className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:outline-2 focus:outline-primary"
                  placeholder={hindi ? "अपना जवाब लिखें…" : "Type a customer reply…"}
                  value={draft} onChange={e => setDraft(e.target.value)} />
                <Button type="submit" aria-label="Send reply" className="size-10" disabled={!draft.trim()}><Send size={17} /></Button>
              </div>
              <div className="flex flex-wrap items-center gap-1 text-xs text-slate-500">
                <span className="mr-1">{call.language ? "Switch anytime" : "Choose"}</span>
                {(["English", "Hindi"] as const).map(language => (
                  <Button key={language} type="button" variant="ghost" className="bg-indigo-50 px-2 py-1 text-xs text-primary"
                    aria-pressed={language === call.language} disabled={language === call.language}
                    onClick={() => onChange(reply(call, language))}>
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
