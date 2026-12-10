// The one way a model-written part may reach the business's data (Plan A Phase 3, D-403). It runs in the visitor's
// browser and calls only this site's own routes (/api/data/<table>, /api/site/<call>), which check the site's route
// list (lib/routes.json) and send the call on to FORGE with the site's key; the key never reaches the browser.
// The safety scan allows a part to import this file only when its plan says which tables it reads or sends to, and
// every call must name one of those tables as a plain string.

export type Row = Record<string, unknown>

export interface Sent {
  ok: boolean
  message: string
  /** The short code the visitor can use later (to track an order), when the site gives one. */
  code?: string
  /** The field the message is about, when the site refused a value. */
  field?: string | null
}

const SENDING_FAILED = "We couldn't send that. Please check your connection and try again."

/** The rows of one of the business's lists (a menu, a price list, the time slots). Empty when none can be read. */
export async function listRows(table: string, opts: { limit?: number } = {}): Promise<Row[]> {
  try {
    const res = await fetch(`/api/data/${encodeURIComponent(table)}`, { cache: "no-store" })
    const body = (await res.json().catch(() => ({}))) as { rows?: unknown }
    const rows = Array.isArray(body.rows) ? (body.rows as Row[]) : []
    return opts.limit ? rows.slice(0, opts.limit) : rows
  } catch {
    return []
  }
}

/** Send one record to the business (a request, an order, a sign-up). The site checks every field again. */
export async function submitRow(table: string, values: Record<string, unknown>): Promise<Sent> {
  try {
    const res = await fetch(`/api/data/${encodeURIComponent(table)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(values),
    })
    const body = (await res.json().catch(() => ({}))) as Record<string, unknown>
    return {
      ok: res.ok && body.ok !== false,
      message: typeof body.message === "string" ? body.message : res.ok ? "Sent. Thank you!" : SENDING_FAILED,
      code: typeof body.code === "string" ? body.code : undefined,
      field: typeof body.field === "string" ? body.field : null,
    }
  } catch {
    return { ok: false, message: SENDING_FAILED }
  }
}

/** Run one of the site's visitor calls (find my booking, track my order) with what the visitor typed. */
export async function callRecipe(name: string, args: Record<string, string>): Promise<Row & { ok: boolean }> {
  try {
    const res = await fetch(`/api/site/${encodeURIComponent(name)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(args),
    })
    const body = (await res.json().catch(() => ({}))) as Row
    return { ...body, ok: res.ok && body.ok !== false }
  } catch {
    return { ok: false, message: SENDING_FAILED }
  }
}
