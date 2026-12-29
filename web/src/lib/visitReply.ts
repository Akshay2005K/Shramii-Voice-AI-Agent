import type { Language } from "./language.ts"

export function questionType(text: string): "address" | "other" | undefined {
  const value = text.toLowerCase().trim()
  const address = /\b(?:address|adress|pata|patha|location)\b|पता|पते|एड्रेस|लोकेशन/u.test(value)
  const question = /[?？]/.test(value) ||
    /^(?:what|when|where|why|how|who|which|can you|could you|do you|did you|will you|is there|kya|kab|kitna|kaise)\b/.test(value) ||
    /\bkya$|^(?:क्या|कब|कितन|कैसे|कौन|कहाँ)|क्या$/u.test(value)

  // Spoken transcripts may omit question marks, especially in mixed Hindi/English.
  if (address && (question || /\b(?:know|aapko|apko|tumko|tumhe|malum|maalum)\b|आपको|तुम्हें|मालूम/.test(value))) {
    return "address"
  }
  return question ? "other" : undefined
}

export function addressAnswer(language: Language, area?: string, landmark?: string) {
  const hindi = language === "Hindi"
  const facts = [hindi ? "मेरे पास आपका पूरा पता नहीं है।" : "I don’t have your full address."]
  if (area) facts.push(hindi ? "बुकिंग का इलाका " + area + " है।" : "The booking area is " + area + ".")
  if (landmark) facts.push(hindi ? "आपने पास की जगह बताई थी “" + landmark + "”।" : "You mentioned “" + landmark + "” as the landmark.")
  return facts.join(" ")
}

// Check for a time preference only. Availability is a separate scheduling decision.
export function hasVisitTime(text: string): boolean {
  const value = text.toLowerCase().replace(/[०-९]/g, d => String("०१२३४५६७८९".indexOf(d)))
  if (/\b(?:maybe|sometime|unsure|not sure|not available|nahi|nahin|shayad)\b|शायद|नहीं/.test(value)) return false

  // Reject impossible clock values even if a later part of the reply looks valid.
  const clocks = value.matchAll(/\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m|p\.?m)?\b/g)
  for (const [, hour, minute, suffix] of clocks) {
    if (+hour > 23 || +minute > 59 || (suffix && (+hour < 1 || +hour > 12))) return false
  }
  const clock = /\b(?:[01]?\d|2[0-3]):[0-5]\d\b/
  const range = /\b(?:[01]?\d|2[0-3])\s*(?:-|–|—|to|se|से|and)\s*(?:[01]?\d|2[0-3])\b/
  const hour = /(?:\b(?:0?[1-9]|1[0-2]|ek|do|teen|char|chaar|paanch|chhe|saat|aath|nau|das|gyarah|barah)|एक|दो|तीन|चार|पाँच|पांच|छह|सात|आठ|नौ|दस|ग्यारह|बारह)\s*(?:[ap]\.?m\b|baje\b|बजे|o['’]clock\b)/
  return clock.test(value) || range.test(value) || hour.test(value) || /\bnoon\b|दोपहर बारह/.test(value)
}
