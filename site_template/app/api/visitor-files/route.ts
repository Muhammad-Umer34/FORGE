// A photo a visitor attaches to a form (D-270): passed to FORGE with the site's key, which checks, cleans and keeps
// it private. Only one file, at most 2 MB, is passed on.
import { forgeUpload } from "@/lib/forge"
import { REFUSED, listed } from "@/lib/routes"

const MAX_BYTES = 2_621_440

export async function POST(request: Request) {
  if (!listed("upload", null)) return Response.json({ ok: false, message: REFUSED.upload }, { status: 404 })
  const form = await request.formData().catch(() => null)
  const file = form?.get("file")
  if (!(file instanceof File)) return Response.json({ ok: false, message: "Please choose a photo." }, { status: 422 })
  if (file.size > MAX_BYTES) return Response.json({ ok: false, message: "Please use a photo under 2 MB." }, { status: 413 })
  const body = new FormData()
  body.append("file", file)
  const answer = await forgeUpload(body)
  return Response.json(answer.body, { status: answer.status })
}
