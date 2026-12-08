// The owner's item photos (D-268): read from FORGE with the site's key, so the key never reaches the browser.
import { forgeFile } from "@/lib/forge"
import { listed } from "@/lib/routes"

type Ctx = { params: Promise<{ id: string }> }

export async function GET(_request: Request, ctx: Ctx) {
  const { id } = await ctx.params
  if (!/^[0-9a-f-]{36}$/.test(id) || !listed("photo", null)) return new Response(null, { status: 404 })
  const res = await forgeFile(`photos/${id}`)
  if (!res || !res.ok) return new Response(null, { status: res?.status === 404 ? 404 : 502 })
  return new Response(res.body, {
    headers: { "Content-Type": res.headers.get("Content-Type") ?? "image/jpeg",
               "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff" },
  })
}
