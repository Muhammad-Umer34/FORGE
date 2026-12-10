// How the site's server reaches its data (D-247): every form and list goes through FORGE's site data API with this
// site's secret key. Only route handlers and server pages (lib/site-lists.ts) import this file, and model-written
// parts may not import it (the safety scan, D-401). FORGE_SITE_KEY has no NEXT_PUBLIC_ prefix, so Next never puts it
// in a browser bundle; the check below also stops any browser use.

const TIMEOUT_MS = 20_000          // the first request of a minute may wait for a new database connection

export interface ForgeAnswer {
  status: number
  body: Record<string, unknown>
}

function connected(): { url: string; key: string } | null {
  if (typeof window !== "undefined") return null      // never in the browser (D-401)
  const url = process.env.FORGE_API_URL
  const key = process.env.FORGE_SITE_KEY
  return url && key ? { url: url.replace(/\/$/, ""), key } : null
}

/** Ask FORGE; FORGE's own status and plain message are passed back to the visitor unchanged. */
export async function forge(path: string, init: { method: "GET" | "POST"; body?: unknown }): Promise<ForgeAnswer> {
  const link = connected()
  if (!link) {
    return { status: 503, body: { ok: false, message: "Saving is not switched on for this preview yet." } }
  }
  try {
    const res = await fetch(`${link.url}/api/site-data/${path}`, {
      method: init.method,
      headers: { "Content-Type": "application/json", "X-Forge-Site-Key": link.key },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    const body = (await res.json().catch(() => ({}))) as Record<string, unknown>
    return { status: res.status, body }
  } catch {
    return { status: 502, body: { ok: false, message: "We couldn't reach our booking system. Please try again." } }
  }
}

/** A file from FORGE (an item photo, D-268), passed through as it came; null when FORGE cannot be reached. */
export async function forgeFile(path: string): Promise<Response | null> {
  const link = connected()
  if (!link) return null
  try {
    return await fetch(`${link.url}/api/site-data/${path}`, {
      headers: { "X-Forge-Site-Key": link.key }, cache: "no-store", signal: AbortSignal.timeout(TIMEOUT_MS),
    })
  } catch {
    return null
  }
}

/** A visitor's photo passed on to FORGE as it came (D-270); FORGE checks and cleans it. */
export async function forgeUpload(body: FormData): Promise<ForgeAnswer> {
  const link = connected()
  if (!link) return { status: 503, body: { ok: false, message: "Sending photos is not switched on for this preview yet." } }
  try {
    const res = await fetch(`${link.url}/api/site-data/visitor-files`, {
      method: "POST", headers: { "X-Forge-Site-Key": link.key }, body, cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    return { status: res.status, body: (await res.json().catch(() => ({}))) as Record<string, unknown> }
  } catch {
    return { status: 502, body: { ok: false, message: "We couldn't send the photo. Please try again." } }
  }
}
