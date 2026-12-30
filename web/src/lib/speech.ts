// Preserve the first transcript. Surface alternatives for review, never auto-fill a place name.
export function landmarkOptions(draft: string) {
  const options = new Set<string>()
  const metro = draft.trim().match(/^(?:(near|opposite|behind|beside|next to)\s+)?(?:the\s+)?j[ae]y[ai]?\s*n[au]g[aeu]r\s+metro(?:\s+station)?[.!?, ]*$/i)
  if (metro && !/jayanagar metro station/i.test(draft)) {
    const prefix = metro[1] ? metro[1][0].toUpperCase() + metro[1].slice(1) : "Near"
    options.add(prefix + " Jayanagar Metro Station")
  }
  const temple = /^(?:(near|opposite|behind|beside|next to)\s+)?(?:the\s+)?(?:k[ae]l[ai]\s*k[au]m(?:bh?|p)[ai]?\s+)?(?:temple|mandir)[.!?, ]*$/i
  const match = draft.trim().match(temple)
  if (match && !/\bkalikamba temple\b/i.test(draft)) {
    const prefix = match[1] ? match[1][0].toUpperCase() + match[1].slice(1) : "Near"
    options.add(prefix + " Kalikamba Temple")
  }
  if (/^(?:मंदिर|मन्दिर)(?: के पास)?[।. ]*$/.test(draft.trim())) {
    options.add("कालिकाम्बा मंदिर के पास")
  }
  return [...options].filter(text => text.length <= 500 &&
    text.toLowerCase() !== draft.trim().toLowerCase()).slice(0, 3)
}
