// One route for every call the site lists (its own route list, lib/routes.json): /api/site/<route name>. A name that
// is not in the list is refused. The work is done by the same handlers as the older /api/data/... URLs, which keep
// working, so a call has one behaviour whichever address it comes by.
import * as data from "@/app/api/data/[table]/route"
import * as times from "@/app/api/data/[table]/availability/route"
import * as photo from "@/app/api/photos/[id]/route"
import * as upload from "@/app/api/visitor-files/route"
import { forge } from "@/lib/forge"
import { named } from "@/lib/routes"

type Ctx = { params: Promise<{ path: string[] }> }

async function dispatch(request: Request, ctx: Ctx, method: "GET" | "POST") {
  const { path } = await ctx.params
  const route = path.length >= 1 ? named(path[0]) : null
  if (!route || route.method !== method) {
    return Response.json({ ok: false, message: "This site has no such call." }, { status: 404 })
  }
  const table = Promise.resolve({ table: route.table ?? "" })
  switch (route.kind) {
    case "submit": return data.POST(request, { params: table })
    case "list": return data.GET(request, { params: table })
    case "times": return times.GET(request, { params: table })
    case "upload": return upload.POST(request)
    case "recipe": {                                   // a call the site's list describes (track, cancel, ...): only what
      const body = (await request.json().catch(() => null)) as Record<string, unknown> | null   // the visitor typed goes on
      const typed: Record<string, string> = {}
      for (const [key, value] of Object.entries(body ?? {}).slice(0, 4)) {
        if (/^[a-z][a-z0-9_]{0,20}$/.test(key)) typed[key] = String(value ?? "").slice(0, 100)
      }
      const answer = await forge(`call/${route.name}`, { method: "POST", body: typed })
      return Response.json(answer.body, { status: answer.status })
    }
    case "photo": return photo.GET(request, { params: Promise.resolve({ id: path[1] ?? "" }) })
  }
}

export const GET = (request: Request, ctx: Ctx) => dispatch(request, ctx, "GET")
export const POST = (request: Request, ctx: Ctx) => dispatch(request, ctx, "POST")
