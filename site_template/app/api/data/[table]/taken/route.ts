// Options already taken on a booking form (data blocks): ?field=car and the visitor's other picks go to FORGE, which
// answers with the ids a "no two with the same …" rule would refuse. The database checks every booking again.
import { forge } from "@/lib/forge"
import { REFUSED, listed } from "@/lib/routes"

type Ctx = { params: Promise<{ table: string }> }

export async function GET(request: Request, ctx: Ctx) {
  const { table } = await ctx.params
  if (!/^[a-z][a-z0-9_]{0,40}$/.test(table) || !listed("taken", table)) {
    return Response.json({ ok: false, message: REFUSED.taken }, { status: 404 })
  }
  const query = new URL(request.url).searchParams
  const kept = new URLSearchParams()
  query.forEach((value, name) => {
    if (/^[a-z][a-z0-9_]{0,40}$/.test(name) && value.length <= 64) kept.set(name, value)
  })
  const answer = await forge(`${table}/taken?${kept.toString()}`, { method: "GET" })
  return Response.json(answer.body, { status: answer.status })
}
