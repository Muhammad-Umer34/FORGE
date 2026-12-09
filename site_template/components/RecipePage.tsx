"use client"

// A call the owner asked for that lets a visitor look at or change their own record (D-326): track an order, cancel a
// booking, list their own requests. FORGE draws it from the call's recipe, so one component serves every such page.
// What the visitor types and what is shown come from the recipe; only the typed words go to /api/site/<call>.
import React, { useId, useState } from "react"
import { CheckCircle2, Circle, Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { cn } from "@/lib/utils"

interface Typed { name: string; match?: string; label: string; kind: "text" | "phone" | "email" }   // match: the recipe's own rule, sent by the generator, not drawn
interface Shown { name: string; label: string; kind: "text" | "datetime" }
export interface RecipePageProps {
  call: string
  title?: string
  intro?: string
  op: "find" | "list" | "set"
  inputs: Typed[]
  returns: Shown[]
  set?: { field: string; to: string }
  steps?: string[]
  className?: string
}

type Row = Record<string, unknown>

function show(value: unknown, kind: Shown["kind"]): string {
  if (value === null || value === undefined || value === "") return "-"
  if (kind === "datetime") {
    const d = new Date(String(value))
    return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString()
  }
  return String(value)
}

export function RecipePage({ call, title, intro, op, inputs, returns, set, steps, className }: RecipePageProps) {
  const id = useId()
  const [typed, setTyped] = useState<Record<string, string>>({})
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  const [rows, setRows] = useState<Row[] | null>(null)
  const [problem, setProblem] = useState("")
  const ready = inputs.every((i) => (typed[i.name] ?? "").trim()) && (op !== "set" || sure)

  async function send(event: React.FormEvent) {
    event.preventDefault()
    setProblem("")
    setRows(null)
    setBusy(true)
    try {
      const res = await fetch(`/api/site/${call}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(typed),
      })
      const answer = (await res.json().catch(() => ({}))) as Row & { ok?: boolean; message?: string; rows?: Row[] }
      if (res.ok && answer.ok) setRows(op === "list" ? (answer.rows ?? []) : [answer])
      else setProblem(answer.message || "Something went wrong. Please try again.")
    } catch {
      setProblem("We couldn't reach the site. Please check your connection and try again.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className={cn("w-full py-16 sm:py-24 bg-background", className)}>
      <div className="max-w-xl mx-auto px-4 sm:px-6 lg:px-8">
        {title && <h2 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">{title}</h2>}
        {intro && <p className="mt-3 text-muted-foreground">{intro}</p>}
        <form onSubmit={send} noValidate className="mt-8 grid gap-5 rounded-xl border border-border bg-card p-6">
          {inputs.map((i) => (
            <div key={i.name} className="space-y-2">
              <Label htmlFor={`${id}-${i.name}`}>{i.label}</Label>
              <Input id={`${id}-${i.name}`} value={typed[i.name] ?? ""} maxLength={100} autoComplete="off"
                     type={i.kind === "phone" ? "tel" : i.kind === "email" ? "email" : "text"}
                     onChange={(e) => setTyped({ ...typed, [i.name]: e.target.value })} />
            </div>
          ))}
          {op === "set" && set && (
            <label className="flex items-start gap-3 text-sm text-foreground">
              <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} className="mt-1" />
              <span>Yes, change it to &ldquo;{set.to}&rdquo;.</span>
            </label>
          )}
          <div>
            <Button type="submit" disabled={busy || !ready}>
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />}
              {op === "set" && set ? `Change to ${set.to}` : "Show me"}
            </Button>
          </div>
        </form>
        <div role="status" aria-live="polite" className="mt-6 space-y-4">
          {problem && <p className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">{problem}</p>}
          {rows && rows.length === 0 && (
            <p className="rounded-md bg-muted px-3 py-2 text-sm text-muted-foreground">Nothing found for those details.</p>
          )}
          {rows?.map((row, n) => {
            const at = steps && typeof row.status === "string" ? steps.indexOf(row.status) : -1
            return (
              <div key={n} className="rounded-md bg-primary/10 px-4 py-3 text-sm text-foreground">
                {op === "set" && <p className="mb-2 flex items-center gap-2 font-medium">
                  <CheckCircle2 className="h-4 w-4 text-primary" aria-hidden="true" /> Done</p>}
                <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
                  {returns.map((r) => (
                    <React.Fragment key={r.name}>
                      <dt className="text-muted-foreground">{r.label}</dt>
                      <dd className="font-medium">{show(row[r.name], r.kind)}</dd>
                    </React.Fragment>
                  ))}
                </dl>
                {at >= 0 && steps && (
                  <ol className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
                    {steps.map((s, i) => (
                      <li key={s} className={cn("flex items-center gap-1", i <= at ? "text-foreground" : "text-muted-foreground")}>
                        {i <= at ? <CheckCircle2 className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
                                 : <Circle className="h-3.5 w-3.5" aria-hidden="true" />}
                        {s}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )
          })}
        </div>
      </div>
    </section>
  )
}
