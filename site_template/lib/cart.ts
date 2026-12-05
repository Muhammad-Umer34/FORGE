// The visitor's order cart, kept in this browser only (localStorage), one cart per site key (D-283). Menu cards add
// to it, the side panel / bottom bar shows it, and the order form sends it as the order's items.
"use client"

import { useCallback, useEffect, useState } from "react"

export interface CartLine {
  id: string
  name: string
  price?: string
  quantity: number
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

/** "Rs. 1,500" or "$18.50" -> 1500 / 18.5; undefined when the text holds no number (an item without a price). */
export function priceOf(text: string | undefined): number | undefined {
  const found = /\d[\d,]*(?:\.\d+)?/.exec(text || "")
  return found ? Number(found[0].replace(/,/g, "")) : undefined
}

/** The total of the lines, or undefined when any line has no price (no half totals). */
export function totalOf(lines: CartLine[]): number | undefined {
  const prices = lines.map((l) => priceOf(l.price))
  return lines.length && prices.every((p) => p !== undefined) ? lines.reduce((sum, l, i) => sum + (prices[i] as number) * l.quantity, 0) : undefined
}

export function money(n: number): string {
  return `Rs. ${n.toLocaleString("en-PK", { maximumFractionDigits: 2 })}`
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
  const add = (item: { id?: string; name: string; price?: string }) => change((all) => {
    const id = item.id || item.name
    const have = all.find((l) => l.id === id)
    if (have) return all.map((l) => l === have ? { ...l, quantity: Math.min(l.quantity + 1, MAX_QUANTITY) } : l)
    return all.length >= MAX_LINES ? all : [...all, { id, name: item.name, price: item.price, quantity: 1 }]
  })
  const setQuantity = (id: string, quantity: number) => change((all) =>
    all.flatMap((l) => l.id !== id ? [l] : quantity <= 0 ? [] : [{ ...l, quantity: Math.min(quantity, MAX_QUANTITY) }]))
  const clear = () => change(() => [])
  const count = lines.reduce((n, l) => n + l.quantity, 0)
  return { lines, count, total: totalOf(lines), add, setQuantity, clear }
}
