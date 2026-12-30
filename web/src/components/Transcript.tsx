import type { Call } from "@/lib/api"
import { cn } from "@/lib/utils"

export function Transcript({ turns }: { turns: Call["turns"] }) {
  return turns.map((turn, i) => (
    <div key={i} className={cn("w-fit max-w-[90%]", turn.role === "customer" && "ml-auto")}>
      <p className={cn("mb-1 text-xs font-medium text-slate-500", turn.role === "customer" && "text-right")}>
        {turn.role === "customer" ? "Customer" : "DoorStepAI"}
      </p>
      <div lang={turn.language === "Hindi" ? "hi" : "en"}
        className={cn("rounded-xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-line wrap-anywhere",
          turn.role === "agent" ? "rounded-tl-sm border border-slate-200 bg-white" : "rounded-tr-sm bg-primary text-white")}>
        {turn.text}
      </div>
    </div>
  ))
}
