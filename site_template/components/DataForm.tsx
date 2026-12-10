"use client"

// One form for everything a visitor sends (D-248): the Backend Agent writes its spec from the plan (lib/forms.json),
// so every field the site keeps is here, including the ones the owner added. Lists (services, stylists) and free
// times come from the site's own data routes; the server checks everything again and answers in plain words.

import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from "react"
import { CheckCircle2, Loader2, Minus, Plus, Trash2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"
import { money, useCart } from "@/lib/cart"
import { locale } from "@/lib/locale"
import { usesCode } from "@/lib/routes"

export interface DataFormField {
  name: string
  label: string
  kind: string
  required: boolean
  personal?: boolean
  options?: string[]
  multiple?: boolean
  list?: { table: string; label: string }
  min?: number
  max?: number
  max_length?: number
  default?: string
  showWhen?: { field: string; value: string }   // shown only while that choice is picked (an address for delivery)
  narrow?: { by: string; match: string }[]      // only rows whose `match` is the value picked in field `by`
  free?: string[]                               // taken options are hidden once these other fields are picked
}

/** A value worked out from others (data blocks): a number, one of the form's fields, or a field of a picked row. */
export interface WorkedTerm { number?: number; field?: string; table?: string; column?: string }
export interface Worked { field: string; label: string; kind: string; op: string; terms: WorkedTerm[] }

export interface DataFormSpec {
  table: string
  label?: string
  fields: DataFormField[]
  consent?: boolean
  items?: { table: string; label?: string; fields: DataFormField[] }
  /** An order with a menu (D-283): the items come from the visitor's cart, kept in the browser under `key`. */
  cart?: { key: string; menuHref?: string }
  times?: { field: string; picks: string[]; slots?: boolean; also?: string[] }   // slots: pick a day, then one of its free slots (a list row)
  worked?: Worked[]
  texts?: Record<string, string>
}

export interface DataFormProps {
  spec: DataFormSpec
  className?: string
}

type Values = Record<string, string | boolean | string[]>
type Row = Record<string, unknown> & { id: string }

const INPUT_TYPES: Record<string, string> = {
  email: "email", phone: "tel", url: "url", image: "url", number: "number", money: "number", duration: "number",
  date: "date", time: "time", datetime: "datetime-local",
}

/** The list's rows, and whether they have been read (a new site's lists start empty). */
function useList(table: string | undefined): [Row[], boolean] {
  const [rows, setRows] = useState<Row[]>([])
  const [loaded, setLoaded] = useState(false)
  useEffect(() => {
    if (!table) return
    let live = true
    fetch(`/api/data/${table}`)
      .then((r) => r.json())
      .then((body) => { if (live && Array.isArray(body?.rows)) { setRows(body.rows as Row[]); setLoaded(true) } })
      .catch(() => {})
    return () => { live = false }
  }, [table])
  return [rows, loaded]
}

/** Several lists at once (the rows a worked-out value reads), by table name. */
function useLists(tables: string[]): Record<string, Row[]> {
  const [lists, setLists] = useState<Record<string, Row[]>>({})
  const key = Array.from(new Set(tables)).sort().join(",")
  useEffect(() => {
    if (!key) return
    let live = true
    Promise.all(key.split(",").map((t) => fetch(`/api/data/${t}`).then((r) => r.json()).then((b) => [t, Array.isArray(b?.rows) ? b.rows : []] as const).catch(() => [t, []] as const)))
      .then((all) => { if (live) setLists(Object.fromEntries(all)) })
    return () => { live = false }
  }, [key])
  return lists
}

/** Ids a "no two with the same …" rule would refuse with the visitor's other picks; null until they are all picked. */
function useTaken(table: string | undefined, field: DataFormField, values: Values): string[] | null {
  const [taken, setTaken] = useState<string[] | null>(null)
  const others = field.free ?? []
  const picks: [string, string][] = others.map((n) => [n, String(values[n] ?? "")])
  const ready = !!table && others.length > 0 && picks.every(([, v]) => v)
  const query = ready ? new URLSearchParams([["field", field.name], ...picks]).toString() : ""
  useEffect(() => {
    if (!query) { setTaken(null); return }
    let live = true
    fetch(`/api/data/${table}/taken?${query}`)
      .then((r) => r.json())
      .then((b) => { if (live) setTaken(Array.isArray(b?.taken) ? b.taken.map(String) : []) })
      .catch(() => { if (live) setTaken([]) })
    return () => { live = false }
  }, [table, query])
  return taken
}

const NOTHING_YET = "This list is not ready yet. Please contact us directly to book or order."

function ListSelect({ field, id, value, invalid, describedBy, onChange, values = {}, table }: {
  field: DataFormField; id: string; value: string; invalid: boolean; describedBy?: string; onChange: (v: string) => void
  values?: Values; table?: string
}) {
  const [all, loaded] = useList(field.list?.table)
  const labelKey = field.list?.label ?? "name"
  const waiting = (field.narrow ?? []).some((n) => !values[n.by])
  const taken = useTaken(table, field, values)
  const rows = waiting ? [] : all.filter((r) => (field.narrow ?? []).every((n) => String(r[n.match] ?? "") === String(values[n.by] ?? ""))
                                              && !(taken ?? []).includes(r.id))
  const gone = !!value && loaded && !waiting && !rows.some((r) => r.id === value)
  useEffect(() => { if (gone) onChange("") }, [gone, onChange])          // an earlier pick changed: this one no longer fits
  const empty = waiting ? "Choose the options above first" : rows.length ? "Choose…" : loaded ? "None free" : "Loading…"
  return (
    <>
    <select id={id} value={gone ? "" : value} required={field.required} aria-invalid={invalid} aria-describedby={describedBy}
            onChange={(e) => onChange(e.target.value)}
            className="flex h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 aria-invalid:border-destructive">
      <option value="">{empty}</option>
      {rows.map((r) => <option key={r.id} value={r.id}>{String(r[labelKey] ?? r.id)}</option>)}
    </select>
    {loaded && !all.length && <p role="status" className="mt-1 text-xs text-muted-foreground">{NOTHING_YET}</p>}
    {loaded && all.length > 0 && !waiting && !rows.length && (
      <p role="status" className="mt-1 text-xs text-muted-foreground">Nothing is free for these choices. Please change one of them.</p>
    )}
    </>
  )
}

/** The worked-out values, shown as the visitor picks; the database works them out again when the form is sent. */
function WorkedValues({ worked, values }: { worked: Worked[]; values: Values }) {
  const lists = useLists(worked.flatMap((w) => w.terms.map((t) => t.table ?? "")).filter(Boolean))
  const term = (t: WorkedTerm): number | null => {
    if (t.number !== undefined) return t.number
    const picked = values[t.field ?? ""]
    if (!t.table) return picked === undefined || picked === "" ? null : Number(picked)
    const row = (lists[t.table] ?? []).find((r) => r.id === picked)
    const v = row?.[t.column ?? ""]
    return v === undefined || v === null || v === "" ? null : Number(v)
  }
  return (
    <div className="space-y-1 sm:col-span-2" aria-live="polite">
      {worked.map((w) => {
        const nums = w.terms.map(term)
        const known = nums.filter((n): n is number => n !== null && !Number.isNaN(n))
        let total: number | null = null
        if (known.length && (w.op === "sum" || w.op === "difference")) {
          total = w.op === "sum" ? known.reduce((a, b) => a + b, 0) : known.slice(1).reduce((a, b) => a - b, known[0])
        } else if (known.length === nums.length) {
          total = w.op === "product" ? known.reduce((a, b) => a * b, 1) : w.op === "min" ? Math.min(...known) : Math.max(...known)
        }
        return (
          <p key={w.field} className="flex justify-between text-sm">
            <span className="text-muted-foreground">{w.label}</span>
            <span className="font-semibold text-foreground">
              {total === null ? "Shown once you choose" : w.kind === "money" ? money(total, locale) : total.toLocaleString()}
            </span>
          </p>
        )
      })}
    </div>
  )
}

function FieldInput({ field, id, value, invalid, describedBy, onChange, values, table }: {
  field: DataFormField; id: string; value: Values[string] | undefined; invalid: boolean; describedBy?: string
  onChange: (v: Values[string]) => void; values?: Values; table?: string
}) {
  const common = { id, required: field.required, "aria-invalid": invalid, "aria-describedby": describedBy }
  if (field.kind === "reference") {
    return <ListSelect field={field} id={id} value={String(value ?? "")} invalid={invalid} describedBy={describedBy}
                       onChange={onChange} values={values} table={table} />
  }
  if (field.kind === "boolean") {
    return <input {...common} type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)}
                  className="h-4 w-4 accent-primary" />
  }
  if (field.kind === "choice" && field.options) {
    if (field.multiple) {
      const chosen = Array.isArray(value) ? value : []
      return (
        <div role="group" aria-labelledby={`${id}-label`} className="flex flex-wrap gap-3">
          {field.options.map((o) => (
            <label key={o} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={chosen.includes(o)} className="h-4 w-4 accent-primary"
                     onChange={(e) => onChange(e.target.checked ? [...chosen, o] : chosen.filter((x) => x !== o))} />
              {o}
            </label>
          ))}
        </div>
      )
    }
    return (
      <select {...common} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 aria-invalid:border-destructive">
        <option value="">Choose…</option>
        {field.options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    )
  }
  if (field.kind === "image") {
    return <VisitorPhoto common={common} value={String(value ?? "")} onChange={onChange} />
  }
  if (field.kind === "long_text") {
    return <Textarea {...common} value={String(value ?? "")} maxLength={field.max_length} rows={4}
                     onChange={(e) => onChange(e.target.value)} />
  }
  return (
    <Input {...common} type={INPUT_TYPES[field.kind] ?? "text"} value={String(value ?? "")} maxLength={field.max_length}
           min={field.min} max={field.max} step={field.kind === "money" ? "0.01" : undefined}
           onChange={(e) => onChange(e.target.value)} />
  )
}

/** A photo the visitor attaches (D-270): sent to the site's server at once, which passes it to FORGE; the form keeps
 *  only the returned path. The visitor sees their own picture from the file they chose; nothing is public. */
function VisitorPhoto({ common, value, onChange }: {
  common: Record<string, unknown>; value: string; onChange: (v: string) => void
}) {
  const [state, setState] = useState<string | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])
  return (
    <div className="flex items-center gap-3">
      {value && preview && <img src={preview} alt="" className="h-14 w-14 rounded-md object-cover" />}
      <input {...common} type="file" accept="image/png,image/jpeg,image/webp" className="text-sm"
             onChange={async (e) => {
               const file = e.target.files?.[0]
               if (!file) return
               setState("Uploading…")
               const body = new FormData()
               body.append("file", file)
               try {
                 const res = await fetch("/api/visitor-files", { method: "POST", body })
                 const answer = await res.json().catch(() => ({}))
                 if (!res.ok || typeof answer?.path !== "string") throw new Error(answer?.message)
                 setPreview(URL.createObjectURL(file))
                 onChange(answer.path)
                 setState(null)
               } catch (err) {
                 onChange("")
                 setState(err instanceof Error && err.message ? err.message : "The photo could not be sent. Please try again.")
               }
             }} />
      {state && <span role="status" className="text-xs text-muted-foreground">{state}</span>}
    </div>
  )
}

type Option = { id: string; label: string }

function FreeTimes({ table, field, picks, also, slots, values, id, invalid, onPick }: {
  table: string; field: DataFormField; picks: string[]; also: string[]; slots: boolean; values: Values; id: string; invalid: boolean
  onPick: (value: string) => void
}) {
  const [day, setDay] = useState("")
  const [times, setTimes] = useState<Option[] | null>(null)
  const chosen = String(values[field.name] ?? "")
  const ready = picks.every((p) => values[p])
  // the choices that narrow the free times (instructor, car...) are sent once the visitor has made them
  const narrowing = [...picks, ...also].map((p) => `${p}=${String(values[p] ?? "")}`).join("&")
  useEffect(() => {
    if (!day || !ready) return
    let live = true
    const query = new URLSearchParams({ date: day })
    ;[...picks, ...also].forEach((p) => { if (values[p]) query.set(p, String(values[p])) })
    fetch(`/api/data/${table}/availability?${query.toString()}`)
      .then((r) => r.json())
      .then((body) => {
        if (!live) return
        if (slots) setTimes(Array.isArray(body?.slots) ? body.slots : [])
        else setTimes(Array.isArray(body?.times) ? body.times.map((t: string) => ({ id: `${day}T${t}`, label: t })) : [])
      })
      .catch(() => { if (live) setTimes([]) })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, ready, table, narrowing])
  return (
    <div className="space-y-3">
      <Input id={id} type="date" value={day} aria-invalid={invalid} min={new Date().toISOString().slice(0, 10)}
             onChange={(e) => { setDay(e.target.value); setTimes(null) }} />
      {!ready && <p className="text-xs text-muted-foreground">Choose the options above first to see free times.</p>}
      {day && ready && times === null && <p className="text-xs text-muted-foreground">Looking for free times…</p>}
      {times && times.length === 0 && <p className="text-sm text-muted-foreground">No free times that day. Please try another day.</p>}
      {times && times.length > 0 && (
        <div role="group" aria-label={`Free times on ${day}`} className="flex flex-wrap gap-2">
          {times.map((t) => (
            <button key={t.id} type="button" aria-pressed={chosen === t.id} onClick={() => onPick(t.id)}
                    className={cn("rounded-md border px-3 py-1.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                                  chosen === t.id ? "border-primary bg-primary text-primary-foreground" : "border-border hover:bg-muted")}>
              {t.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export function DataForm({ spec, className }: DataFormProps) {
  const formId = useId()
  const status = useRef<HTMLDivElement>(null)
  const start = Object.fromEntries(spec.fields.filter((f) => f.default !== undefined)
    .map((f) => [f.name, f.kind === "boolean" ? f.default === "true" : String(f.default)]))
  const [values, setValues] = useState<Values>(start)
  const [items, setItems] = useState<Values[]>(spec.items ? [{}] : [])
  const [consent, setConsent] = useState(false)
  const trap = useRef<HTMLInputElement>(null)          // the hidden field only a bot fills in
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const texts = spec.texts ?? {}
  const itemRef = spec.items?.fields.find((f) => f.kind === "reference")
  const [itemList, itemsLoaded] = useList(itemRef?.list?.table)
  const cart = useCart(spec.cart?.key)
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
  const nameKey = itemRef?.list?.label ?? "name"

  // Arrived from a menu's "Order" button (?item=<name>): that item is chosen in the first row (H2, D-265).
  useEffect(() => {
    if (!itemRef || !itemList.length) return
    const wanted = new URLSearchParams(window.location.search).get("item")?.trim().toLowerCase()
    const row = wanted && itemList.find((r) => String(r[itemRef.list?.label ?? "name"] ?? "").trim().toLowerCase() === wanted)
    if (row) setItems((all) => all.length && !all[0][itemRef.name] ? [{ ...all[0], [itemRef.name]: row.id }, ...all.slice(1)] : all)
  }, [itemList, itemRef])

  useEffect(() => { if (message) status.current?.focus() }, [message])

  // What the visitor typed stays while they go to the menu and come back (friend test F4): kept in this tab only,
  // dropped once the form is sent.
  const draftKey = `forge-draft:${spec.table}`
  const restored = useRef(false)
  useEffect(() => {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem(draftKey) || "null")
      if (saved && typeof saved === "object") setValues((v) => ({ ...v, ...saved }))
    } catch { /* a blocked or broken store: the form simply starts empty */ }
    restored.current = true
  }, [draftKey])
  useEffect(() => {
    if (!restored.current) return
    try { window.sessionStorage.setItem(draftKey, JSON.stringify(values)) } catch { /* ignore */ }
  }, [values, draftKey])

  const set = useCallback((name: string, value: Values[string]) => setValues((v) => ({ ...v, [name]: value })), [])

  const setters = useMemo(() => {                   // one stable handler per field, so a list can clear its own pick
    const cache: Record<string, (v: Values[string]) => void> = {}
    return (name: string) => (cache[name] ??= (v: Values[string]) => set(name, v))
  }, [set])
  const shown = (f: DataFormField) => !f.showWhen || String(values[f.showWhen.field] ?? "") === f.showWhen.value
  const needed = (f: DataFormField) => f.required || (!!f.showWhen && shown(f))

  function clean(source: Values, fields: DataFormField[]) {
    const out: Record<string, unknown> = {}
    for (const f of fields.filter(shown)) {
      const v = source[f.name]
      if (v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) continue
      out[f.name] = v
    }
    return out
  }

  async function send(e: React.FormEvent) {
    e.preventDefault()
    setErrors({})
    setMessage(null)
    const missing = spec.fields.filter((f) => needed(f) && shown(f) && f.kind !== "boolean" && !values[f.name])
    if (missing.length) {
      setErrors(Object.fromEntries(missing.map((f) => [f.name, `Please fill in '${f.label}'.`])))
      setMessage({ ok: false, text: `Please fill in '${missing[0].label}'.` })
      return
    }
    const body: Record<string, unknown> = clean(values, spec.fields)
    if (spec.cart && itemRef) {                       // the cart's lines are the order's items (a menu row's id, or its name)
      if (!cart.lines.length) {
        setMessage({ ok: false, text: "Your order is empty. Please add something from the menu first." })
        return
      }
      const lines = cart.lines.map((l) => ({
        line: l, row: itemList.find((r) => r.id === (l.item ?? l.id)) ?? itemList.find((r) => String(r[nameKey] ?? "").trim().toLowerCase() === l.name.trim().toLowerCase()),
      }))
      const gone = lines.find((x) => !x.row && !UUID.test(x.line.item ?? x.line.id))
      if (gone) {
        setMessage({ ok: false, text: `'${gone.line.name}' is not on the menu yet. Please remove it from your order.` })
        return
      }
      const takesOption = spec.items?.fields.some((f) => f.name === "chosen_option")     // sizes (D-403)
      body.items = lines.map((x) => ({ [itemRef.name]: x.row?.id ?? x.line.item ?? x.line.id, quantity: x.line.quantity,
        ...(takesOption && x.line.option ? { chosen_option: x.line.option } : {}) }))
    } else if (spec.items) body.items = items.map((i) => clean(i, spec.items!.fields)).filter((i) => Object.keys(i).length)
    if (spec.consent) body.consent = consent
    if (trap.current?.value) body.website = trap.current.value      // a bot filled the hidden field; the server drops it
    setBusy(true)
    try {
      const res = await fetch(`/api/data/${spec.table}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      })
      const answer = await res.json().catch(() => ({}))
      if (res.ok) {
        const thanks = answer.message || texts.successMessage || "Thank you, we've received it."
        const keep = answer.code && usesCode(spec.table) ? ` Your code is ${answer.code}. Keep it.` : ""
        setMessage({ ok: true, text: thanks + keep })
        setValues(start)
        try { window.sessionStorage.removeItem(draftKey) } catch { /* ignore */ }
        setItems(spec.items ? [{}] : [])
        if (spec.cart) cart.clear()
        setConsent(false)
      } else {
        if (answer.field) setErrors({ [answer.field]: answer.message })
        setMessage({ ok: false, text: answer.message || "Something went wrong. Please try again." })
      }
    } catch {
      setMessage({ ok: false, text: "We couldn't send that. Please check your connection and try again." })
    } finally {
      setBusy(false)
    }
  }

  const visible = spec.fields.filter((f) => !(spec.times && f.name === spec.times.field) && shown(f))
  const timeField = spec.times ? spec.fields.find((f) => f.name === spec.times!.field) : undefined

  return (
    <section className={cn("w-full py-16 sm:py-24 bg-background", className)}>
      <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
        {texts.badgeText && <p className="text-sm font-medium text-primary">{texts.badgeText}</p>}
        <h2 className="mt-2 text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
          {texts.title || spec.label || "Send us your details"}
        </h2>
        {texts.subtitle && <p className="mt-3 text-muted-foreground">{texts.subtitle}</p>}

        <form onSubmit={send} noValidate aria-describedby={`${formId}-status`}
              className="mt-8 grid gap-5 rounded-xl border border-border bg-card p-6 sm:grid-cols-2">
          {visible.map((f) => {
            const id = `${formId}-${f.name}`
            const err = errors[f.name]
            const wide = f.kind === "long_text" || f.kind === "boolean" || (f.kind === "choice" && f.multiple)
            return (
              <div key={f.name} className={cn("space-y-2", wide && "sm:col-span-2", f.kind === "boolean" && "flex items-center gap-3 space-y-0")}>
                <Label htmlFor={id} id={`${id}-label`} className={f.kind === "boolean" ? "order-last" : undefined}>
                  {f.label}{needed(f) && <span aria-hidden="true" className="text-destructive"> *</span>}
                </Label>
                <FieldInput field={f} id={id} value={values[f.name]} invalid={!!err} values={values} table={spec.table}
                            describedBy={err ? `${id}-error` : undefined} onChange={setters(f.name)} />
                {err && <p id={`${id}-error`} className="text-xs text-destructive">{err}</p>}
              </div>
            )
          })}

          {timeField && spec.times && (
            <div className="space-y-2 sm:col-span-2">
              <Label htmlFor={`${formId}-when`}>
                {timeField.label}{timeField.required && <span aria-hidden="true" className="text-destructive"> *</span>}
              </Label>
              <FreeTimes table={spec.table} field={timeField} picks={spec.times.picks} also={spec.times.also ?? []}
                         slots={!!spec.times.slots} values={values}
                         id={`${formId}-when`} invalid={!!errors[timeField.name]} onPick={(value) => set(timeField.name, value)} />
              {errors[timeField.name] && <p className="text-xs text-destructive">{errors[timeField.name]}</p>}
            </div>
          )}

          {spec.worked && spec.worked.length > 0 && <WorkedValues worked={spec.worked} values={values} />}

          {spec.items && spec.cart && (
            <fieldset className="space-y-3 sm:col-span-2">
              <legend className="text-sm font-medium text-foreground">Your order</legend>
              {cart.lines.length === 0 ? (
                <p role="status" className="text-sm text-muted-foreground">
                  Your order is empty. {spec.cart.menuHref && <a href={spec.cart.menuHref} className="font-medium text-primary underline-offset-2 hover:underline">Choose items from the menu</a>}
                </p>
              ) : (
                <>
                  <ul className="divide-y divide-border rounded-md border border-border">
                    {cart.lines.map((l) => (
                      <li key={l.id} className="flex items-center justify-between gap-3 p-3 text-sm">
                        <span className="min-w-0 flex-1 truncate text-foreground">{l.name}{l.option && <span className="ml-1 text-muted-foreground">({l.option})</span>}{l.price && <span className="ml-2 text-muted-foreground">{l.price}</span>}</span>
                        <span className="flex items-center gap-1">
                          <Button type="button" size="icon" variant="outline" className="h-7 w-7" aria-label={`One less ${l.name}`} onClick={() => cart.setQuantity(l.id, l.quantity - 1)}><Minus className="h-3.5 w-3.5" /></Button>
                          <span className="w-6 text-center" aria-live="polite">{l.quantity}</span>
                          <Button type="button" size="icon" variant="outline" className="h-7 w-7" aria-label={`One more ${l.name}`} onClick={() => cart.setQuantity(l.id, l.quantity + 1)}><Plus className="h-3.5 w-3.5" /></Button>
                        </span>
                      </li>
                    ))}
                  </ul>
                  {cart.total !== undefined && <p className="flex justify-between text-sm font-semibold"><span>Total</span><span>{money(cart.total, locale)}</span></p>}
                  {spec.cart.menuHref && <a href={spec.cart.menuHref} className="text-sm font-medium text-primary underline-offset-2 hover:underline">Add more from the menu</a>}
                </>
              )}
            </fieldset>
          )}
          {spec.items && !spec.cart && (
            <fieldset className="space-y-3 sm:col-span-2">
              <legend className="text-sm font-medium text-foreground">{spec.items.label || "Items"}</legend>
              {items.map((item, n) => (
                <div key={n} className="flex flex-wrap items-end gap-3 rounded-md border border-border p-3">
                  {spec.items!.fields.map((f) => {
                    const id = `${formId}-item-${n}-${f.name}`
                    return (
                      <div key={f.name} className="min-w-[8rem] flex-1 space-y-1">
                        <Label htmlFor={id}>{f.label}</Label>
                        {f.kind === "reference" ? (
                          <>
                            <select id={id} value={String(item[f.name] ?? "")} required={f.required}
                                    onChange={(e) => setItems((all) => all.map((x, i) => i === n ? { ...x, [f.name]: e.target.value } : x))}
                                    className="flex h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
                              <option value="">{itemList.length || !itemsLoaded ? "Choose…" : "Not available yet"}</option>
                              {itemList.map((r) => <option key={r.id} value={r.id}>{String(r[f.list?.label ?? "name"] ?? r.id)}</option>)}
                            </select>
                            {itemsLoaded && !itemList.length && <p role="status" className="text-xs text-muted-foreground">{NOTHING_YET}</p>}
                          </>
                        ) : (
                          <FieldInput field={f} id={id} value={item[f.name]} invalid={false}
                                      onChange={(v) => setItems((all) => all.map((x, i) => i === n ? { ...x, [f.name]: v } : x))} />
                        )}
                      </div>
                    )
                  })}
                  {items.length > 1 && (
                    <Button type="button" variant="ghost" size="sm" aria-label={`Remove item ${n + 1}`}
                            onClick={() => setItems((all) => all.filter((_, i) => i !== n))}>
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  )}
                </div>
              ))}
              {items.length < 50 && (
                <Button type="button" variant="outline" size="sm" onClick={() => setItems((all) => [...all, {}])}>
                  <Plus className="mr-1 h-4 w-4" aria-hidden="true" /> Add item
                </Button>
              )}
            </fieldset>
          )}

          <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
            <label>Leave this empty<input ref={trap} name="website" type="text" tabIndex={-1} autoComplete="off" /></label>
          </div>

          {spec.consent && (
            <div className="flex items-start gap-3 sm:col-span-2">
              <input id={`${formId}-consent`} type="checkbox" checked={consent} required
                     onChange={(e) => setConsent(e.target.checked)} className="mt-1 h-4 w-4 accent-primary" />
              <Label htmlFor={`${formId}-consent`} className="font-normal leading-snug text-muted-foreground">
                {texts.consentText || "I agree that my details are kept to handle this request."}
              </Label>
            </div>
          )}

          <div ref={status} tabIndex={-1} id={`${formId}-status`} role={message?.ok ? "status" : "alert"}
               className="sm:col-span-2 outline-none">
            {message && (
              <p className={cn("flex items-start gap-2 rounded-md px-3 py-2 text-sm",
                               message.ok ? "bg-primary/10 text-foreground" : "bg-destructive/10 text-destructive")}>
                {message.ok && <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />}
                {message.text}
              </p>
            )}
          </div>

          <div className="sm:col-span-2">
            <Button type="submit" disabled={busy} className="w-full sm:w-auto">
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />}
              {texts.submitButtonText || "Send"}
            </Button>
          </div>
        </form>
      </div>
    </section>
  )
}
