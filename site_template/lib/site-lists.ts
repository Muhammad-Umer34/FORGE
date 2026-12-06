// Lists the owner keeps in Site data (H3, D-268): a menu or product grid reads them when the page opens, so the
// owner's own items, prices and categories show without rebuilding the site. Server-only: it goes through
// lib/forge.ts with the site's key. When FORGE cannot be reached (a build, a preview without saving), the page
// shows its samples instead.
import { forge } from "./forge"

export type Row = Record<string, unknown>
/** Item input -> [Site data column, column type]. */
export type ColumnMap = Record<string, [string, string]>

/** The table's rows, or null when FORGE cannot be reached. */
export async function siteRows(table: string): Promise<Row[] | null> {
  const { status, body } = await forge(table, { method: "GET" })
  return status === 200 && Array.isArray(body.rows) ? (body.rows as Row[]) : null
}

function shown(value: unknown, type: string): string {
  if (value === null || value === undefined) return ""
  if (type === "money") {
    const n = Number(value)
    return Number.isFinite(n) ? `Rs. ${n.toLocaleString("en-PK")}` : String(value)
  }
  return String(value)
}

/** The component's items from the rows; its samples when there are no rows yet (a new site's lists start empty). */
export function asItems<T>(rows: Row[] | null, map: ColumnMap, samples: T[]): T[] {
  if (!rows?.length) return samples
  return rows.map((row) =>
    Object.fromEntries(Object.entries(map).map(([input, [column, type]]) =>
      [input, type === "number" ? Number(row[column]) : shown(row[column], type)])) as T)
}

/** "All" and the categories the rows use, in the order they first appear. */
export function asCategories(rows: Row[] | null, column: string, samples: string[]): string[] {
  if (!rows?.length) return samples
  return ["All", ...Array.from(new Set(rows.map((r) => shown(r[column], "text")).filter(Boolean)))]
}
