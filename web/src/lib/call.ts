import { readLanguage, type Language } from "./language.ts"
import { addressAnswer, hasVisitTime, questionType } from "./visitReply.ts"

export const greeting = "Hello! Would you prefer English or Hindi?\nनमस्ते! आप हिंदी में बात करना चाहेंगे या अंग्रेज़ी में?"
export const options = {
  English: ["Confirm", "Cancel", "Reschedule"],
  Hindi: ["पुष्टि करें", "रद्द करें", "समय बदलें"],
}
const prompts = {
  English: {
    menu: "Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule.",
    problem: "What’s wrong with your appliance?",
    landmark: "Which landmark is near your home?",
    time: "What time slot would you prefer?",
    clarify: "Please give a time or range, for example 10 AM to 12 PM.",
    unknown: "I can’t answer that question from the booking details.",
    done: "Thank you. I’ve recorded your details for this simulation.",
    cancelled: "Your simulated visit has been cancelled.",
    confirm: "Visit confirmed.",
    reschedule: "I’ll collect the details for your new time.",
  },
  Hindi: {
    menu: "कल की विज़िट की पुष्टि के लिए 1 दबाएँ, रद्द करने के लिए 2 या समय बदलने के लिए 3 दबाएँ।",
    problem: "आपके उपकरण में क्या समस्या है?",
    landmark: "आपके घर के पास कौन-सी मशहूर जगह है?",
    time: "आप किस समय विज़िट चाहेंगे?",
    clarify: "कृपया समय बताइए, जैसे सुबह 10 से दोपहर 12 बजे तक।",
    unknown: "बुकिंग की जानकारी से मैं इस सवाल का जवाब नहीं दे सकता।",
    done: "धन्यवाद। इस अभ्यास के लिए आपकी जानकारी दर्ज कर ली गई है।",
    cancelled: "इस अभ्यास में आपकी विज़िट रद्द कर दी गई है।",
    confirm: "विज़िट की पुष्टि हो गई है।",
    reschedule: "समय बदलने के लिए कुछ जानकारी चाहिए।",
  },
}

type Detail = "problem" | "landmark" | "time"
type Step = "menu" | Detail | "done" | "cancelled"
type Turn = { role: "customer" | "agent", text: string, language?: Language }
export type Call = {
  area?: string
  language?: Language
  source: "Booking" | "Awaiting choice" | "Requested" | "Detected"
  step: Step
  choice?: "confirm" | "reschedule" | "cancel"
  details: Partial<Record<Detail, string>>
  turns: Turn[]
}

export function startCall(preference?: Language, area?: string): Call {
  return {
    area,
    language: preference,
    source: preference ? "Booking" : "Awaiting choice",
    step: "menu",
    details: {},
    turns: [{ role: "agent", text: preference ? prompts[preference].menu : greeting, language: preference }],
  }
}

export function finished(call: Call) {
  return call.step === "done" || call.step === "cancelled"
}

const nextStep = { problem: "landmark", landmark: "time", time: "done" } as const

export function reply(call: Call, input: string): Call {
  const text = input.trim()
  if (!text || finished(call)) return call

  const signal = readLanguage(text)
  const language = signal.language ?? call.language
  const next = { ...call, language }
  if (signal.request && signal.language) next.source = "Requested"
  else if (language !== call.language) next.source = "Detected"

  let answer = greeting
  if (language) {
    const messages = prompts[language]
    let prefix = ""
    // Language-only requests repeat the unanswered question, never fill a field.
    if (!signal.request && call.language) {
      const question = questionType(text)
      if (question === "address") {
        prefix = addressAnswer(language, call.area, call.details.landmark) + " "
      } else if (question) {
        prefix = messages.unknown + " "
      } else if (call.step === "time" && !hasVisitTime(text)) {
        prefix = messages.clarify + " "
      } else if (call.step === "menu") {
        const key = text.replace(/[१२३]/g, digit => String("०१२३".indexOf(digit)))
        if (key === "2") {
          next.choice = "cancel"
          next.step = "cancelled"
        } else if (key === "1" || key === "3") {
          next.choice = key === "1" ? "confirm" : "reschedule"
          next.step = "problem"
          prefix = messages[next.choice] + " "
        }
      } else if (call.step !== "cancelled" && call.step !== "done") {
        next.details = { ...call.details, [call.step]: text }
        next.step = nextStep[call.step]
      }
    }
    answer = prefix + messages[next.step]
  }
  next.turns = [...call.turns, { role: "customer", text, language: signal.language },
    { role: "agent", text: answer, language }]
  return next
}
