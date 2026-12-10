// The visitor's order cart, kept in this browser only (localStorage), one cart per site key (D-283). Menu cards add
// to it, the side panel / bottom bar shows it, and the order form sends it as the order's items.
"use client"

import { useCallback, useEffect, useState } from "react"

export interface CartLine {
  id: string             // the item's id, plus "|<option>" when the visitor chose an option (D-403)
  name: string
  price?: string
  quantity: number
  item?: string          // the item's own id (without the option)
  option?: string        // the size or flavour chosen, sent as the order line's chosen_option
}

/** The cart line id of an item with an option (each size is its own line). */
export function lineId(item: { id?: string; name: string }, option?: string): string {
  const id = item.id || item.name
  return option ? `${id}|${option}` : id
}

/** An item's options from the owner's text ("Small, Medium, Large") or a list. */
export function optionsOf(value: string | string[] | undefined): string[] {
  const all = Array.isArray(value) ? value : (value || "").split(",")
  return all.map((o) => String(o).trim()).filter(Boolean).slice(0, 12)
}

const EVENT = "forge-cart"
const MAX_LINES = 50
const MAX_QUANTITY = 100

function read(key: string): CartLine[] {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(key) || "[]")
    return Array.isArray(parsed)
      ? parsed.filter((l) => l && typeof l.id === "string" && typeof l.name === "string" && l.quantity > 0).slice(0, MAX_LINES)
      : []
  } catch {
    return []
  }
}

function write(key: string, lines: CartLine[]) {
  window.localStorage.setItem(key, JSON.stringify(lines))
  window.dispatchEvent(new CustomEvent(EVENT, { detail: key }))
}

/** "Rs. 1,500", "£18.50" or "$18.50" -> 1500 / 18.5; undefined when the text holds no number (an item without a price). */
export function priceOf(text: string | undefined): number | undefined {
  const found = /\d[\d,]*(?:\.\d+)?/.exec(text || "")
  return found ? Number(found[0].replace(/,/g, "")) : undefined
}

/** The total of the lines, or undefined when any line has no price (no half totals). */
export function totalOf(lines: CartLine[]): number | undefined {
  const prices = lines.map((l) => priceOf(l.price))
  return lines.length && prices.every((p) => p !== undefined) ? lines.reduce((sum, l, i) => sum + (prices[i] as number) * l.quantity, 0) : undefined
}

/** A total in the site's currency (D-403: pages pass `locale` from lib/locale.ts; the default is the home market). */
export function money(n: number, locale: { currency: string; numberFormat: string } = { currency: "Rs.", numberFormat: "en-PK" }): string {
  const amount = n.toLocaleString(locale.numberFormat, { maximumFractionDigits: 2 })
  return locale.currency ? `${locale.currency} ${amount}` : amount
}

export function useCart(key: string | undefined) {
  const [lines, setLines] = useState<CartLine[]>([])
  useEffect(() => {
    if (!key) return
    const load = () => setLines(read(key))
    load()
    const changed = (e: Event) => { if ((e as CustomEvent).detail === key) load() }
    window.addEventListener(EVENT, changed)
    window.addEventListener("storage", load)
    return () => { window.removeEventListener(EVENT, changed); window.removeEventListener("storage", load) }
  }, [key])

  const change = useCallback((fn: (all: CartLine[]) => CartLine[]) => { if (key) write(key, fn(read(key))) }, [key])
  const add = (item: { id?: string; name: string; price?: string }, option?: string) => change((all) => {
    const id = lineId(item, option)
    const have = all.find((l) => l.id === id)
    if (have) return all.map((l) => l === have ? { ...l, quantity: Math.min(l.quantity + 1, MAX_QUANTITY) } : l)
    return all.length >= MAX_LINES ? all : [...all, { id, name: item.name, price: item.price, quantity: 1,
      ...(option ? { item: item.id || item.name, option } : {}) }]
  })
  const setQuantity = (id: string, quantity: number) => change((all) =>
    all.flatMap((l) => l.id !== id ? [l] : quantity <= 0 ? [] : [{ ...l, quantity: Math.min(quantity, MAX_QUANTITY) }]))
  const clear = () => change(() => [])
  const count = lines.reduce((n, l) => n + l.quantity, 0)
  return { lines, count, total: totalOf(lines), add, setQuantity, clear }
}
