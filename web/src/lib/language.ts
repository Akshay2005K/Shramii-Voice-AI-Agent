export type Language = "English" | "Hindi"

// Only an explicit choice or a strong conversational cue changes the call language.
// Product names, numbers and short acknowledgements carry little language information.
const names = new Map<string, Language>([
  ["hindi", "Hindi"], ["हिंदी", "Hindi"], ["हिन्दी", "Hindi"],
  ["english", "English"], ["inglish", "English"], ["angrezi", "English"],
  ["अंग्रेजी", "English"], ["अंग्रेज़ी", "English"], ["इंग्लिश", "English"],
])
const requestWords = new Set((
  "please pls plz in to switch change back speak talk continue use prefer want language " +
  "can could we you i would like me only let's lets respond reply rather now from on thanks " +
  "mein mai main me se baat bol bolo boliye kijiye kije karo karein kar karna karni sakte hai hain chahiye kripya " +
  "में बात बोल बोलो बोलिए कीजिए करो करें कर करनी करना सकते हैं है कृपया मुझे चाहिए भाषा बदल दीजिए"
).split(" "))
const romanHindi = new Set((
  "namaste namaskar haan nahi nahin mera meri mere mujhe hum kal aap aapko tumko pata patha kya ghar paas wala wali " +
  "mein hai hain hoon ho raha rahi kar kaam kharab paani pani aa rha rhi chahiye " +
  "baje subah dopahar shaam aana kijiye karna theek badal"
).split(" "))
const english = new Set((
  "hello hi yes please confirm cancel reschedule morning afternoon evening tomorrow today " +
  "my our the an is are has have does not isn't doesn't working leaking broken cooling " +
  "water making noise near next opposite behind beside after before between come prefer " +
  "need want would like speak switch change time visit appointment will home it am pm lunch you know"
).split(" "))

export function readLanguage(text: string): { language?: Language, request: boolean } {
  const words = text.normalize("NFC").toLowerCase().replaceAll("’", "'")
    .match(/[\p{L}\p{M}']+/gu) ?? []
  const choices = new Set(words.map(w => names.get(w)).filter(Boolean))
  if (choices.size && words.some(w => ["not", "don't", "nahi", "नहीं", "मत"].includes(w))) {
    return { request: true }
  }
  if (choices.size && words.every(w => names.has(w) || requestWords.has(w))) {
    // A question such as "Hindi or English?" must never silently choose one.
    return { language: choices.size === 1 ? [...choices][0] : undefined, request: true }
  }
  if (choices.size > 1) return { request: true }

  let score = 0
  for (const word of new Set(words)) {
    if (names.has(word)) continue
    if (/\p{Script=Devanagari}/u.test(word)) score += 2
    else if (romanHindi.has(word)) score++
    else if (english.has(word)) score--
  }
  if (Math.abs(score) >= 2 || (words.length === 1 && /^(namaste|namaskar|hello|hi|haan|yes|confirm|cancel|reschedule)$/.test(words[0]))) {
    return { language: score > 0 ? "Hindi" : "English", request: false }
  }
  return { request: false }
}
