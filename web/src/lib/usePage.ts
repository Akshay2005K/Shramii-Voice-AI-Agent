import { useEffect, useState } from "react"

const pages = ["calls", "schedule", "reviews"] as const
export type Page = typeof pages[number]

function read() {
  const [name, caseId] = window.location.hash.slice(1).split("/")
  const page: Page = pages.find(p => p === name) ?? "calls"
  return { page, caseId: page === "reviews" ? caseId : undefined }
}

export function goTo(page: Page, caseId?: string) {
  window.location.hash = caseId ? page + "/" + caseId : page
}

/** Keep the page in the address so the browser's Back button and refresh work. */
export function usePage() {
  const [location, setLocation] = useState(read)
  useEffect(() => {
    function update() {
      setLocation(read())
      window.scrollTo(0, 0)
    }
    window.addEventListener("hashchange", update)
    return () => window.removeEventListener("hashchange", update)
  }, [])
  return location
}
