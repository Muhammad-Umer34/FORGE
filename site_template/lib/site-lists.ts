// Lists the owner keeps in Site data (H3, D-268): a menu or product grid reads them when the page opens, so the
// owner's own items, prices and categories show without rebuilding the site. Server-only: it goes through
// lib/forge.ts with the site's key. When FORGE cannot be reached (a build, a preview without saving), the page
// shows its samples instead.
import { forge } from "./forge"
import { locale } from "./locale"

export type Row = Record<string, unknown>
/** Item input -> [Site data column, column type]. */
export type ColumnMap = Record<string, [string, string]>

/** The table's rows, or null when FORGE cannot be reached. */
export async function siteRows(table: string): Promise<Row[] | null> {
  const { status, body } = await forge(table, { method: "GET" })
  return status === 200 && Array.isArray(body.rows) ? (body.rows as Row[]) : null
}

/** A row's address on its own page: its name in lower case with dashes ("Chicken Karahi" -> "chicken-karahi"). */
export function slugOf(value: unknown): string {
  return String(value ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "")
}

/** The row whose `column` has this slug, or null (FORGE cannot be reached, or no such row). */
export function findRow(rows: Row[] | null, column: string, slug: string): Row | null {
  return rows?.find((r) => slugOf(r[column]) === slug) ?? null
}

export function shownValue(value: unknown, type: string): string {
  return shown(value, type)
}

function shown(value: unknown, type: string): string {
  if (value === null || value === undefined) return ""
  if (type === "money") {
    const n = Number(value)
    if (!Number.isFinite(n)) return String(value)
    const amount = n.toLocaleString(locale.numberFormat)
    return locale.currency ? `${locale.currency} ${amount}` : amount       // the site's own currency (D-403)
  }
  return String(value)
}

/** The component's items from the rows; its samples when there are no rows yet (a new site's lists start empty). */
export function asItems<T>(rows: Row[] | null, map: ColumnMap, samples: T[],
                           link?: { base: string; column: string }): T[] {
  if (!rows?.length) return samples
  return rows.map((row) => ({
    ...Object.fromEntries(Object.entries(map).map(([input, [column, type]]) =>
      [input, type === "number" ? Number(row[column]) : shown(row[column], type)])),
    ...(link ? { href: link.base + slugOf(row[link.column]) } : {}),   // the row's own page (SL-08)
  }) as T)
}

/** "All" and the categories the rows use, in the order they first appear. */
export function asCategories(rows: Row[] | null, column: string, samples: string[]): string[] {
  if (!rows?.length) return samples
  return ["All", ...Array.from(new Set(rows.map((r) => shown(r[column], "text")).filter(Boolean)))]
}
