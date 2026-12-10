// The calls this site may make (the site's own route list, written by FORGE at build into lib/routes.json). A call that
// is not listed is refused here, before it reaches FORGE; FORGE checks the same list again. A site built before the
// list existed has `routes: null` and keeps working as it always did (its table checks still apply).
import file from "./routes.json"

export type Kind = "submit" | "list" | "times" | "taken" | "photo" | "upload" | "recipe"
export interface Recipe { op: "find" | "list" | "set"; table: string; inputs: { name: string; match: string }[] }
export interface Route { name: string; kind: Kind; method: "GET" | "POST"; table: string | null; recipe?: Recipe }

const routes = (file as { routes: Route[] | null }).routes

/** Is this call named in the site's list? `null` list = an older site: everything its tables allowed still is. */
export function listed(kind: Kind, table: string | null): boolean {
  return routes === null || routes.some((r) => r.kind === kind && r.table === table)
}

/** Does a call on this table ask the visitor for the code they were given? Then the form shows that code once sent. */
export function usesCode(table: string): boolean {
  return !!routes?.some((r) => r.kind === "recipe" && r.table === table && r.recipe?.inputs.some((i) => i.match === "id_prefix"))
}

/** A route by its name (for /api/site/<name>); null when the site has no such route. */
export function named(name: string): Route | null {
  return routes?.find((r) => r.name === name) ?? null
}

export const REFUSED: Record<Kind, string> = {
  submit: "This site does not take that form.",
  list: "This site has no such list.",
  times: "This form has no times to choose from.",
  taken: "This form has nothing to check.",
  photo: "Photo not found.",
  upload: "This site does not take photos.",
  recipe: "This site has no way to do that.",
}
