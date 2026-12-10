"use client"

// The visitor's running order (D-283): a side panel on wide screens, a bottom bar on phones. Shown only while the
// cart holds something, and not on the order page itself (the form lists the lines there).
import Link from "next/link"
import { usePathname } from "next/navigation"
import { Minus, Plus, ShoppingBag } from "lucide-react"
import { Button } from "@/components/ui/button"
import { money, useCart } from "@/lib/cart"
import { locale } from "@/lib/locale"

export function CartPanel({ cartKey, orderHref }: { cartKey: string; orderHref: string }) {
  const { lines, count, total, setQuantity } = useCart(cartKey)
  const here = usePathname()
  if (!count || here === orderHref) return null
  return (
    <>
      <aside aria-label="Your order" className="fixed right-4 top-24 z-40 hidden max-h-[70vh] w-72 flex-col gap-3 overflow-y-auto rounded-2xl border border-border bg-card p-4 shadow-lg xl:flex">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-foreground"><ShoppingBag className="h-4 w-4" /> Your order</h2>
        <ul className="space-y-2">
          {lines.map((l) => (
            <li key={l.id} className="flex items-center justify-between gap-2 text-sm">
              <span className="min-w-0 flex-1 truncate text-foreground">{l.name}{l.option && <span className="ml-1 text-muted-foreground">({l.option})</span>}</span>
              <span className="flex items-center gap-1">
                <Button type="button" size="icon" variant="outline" className="h-6 w-6" aria-label={`One less ${l.name}`} onClick={() => setQuantity(l.id, l.quantity - 1)}><Minus className="h-3 w-3" /></Button>
                <span className="w-5 text-center" aria-live="polite">{l.quantity}</span>
                <Button type="button" size="icon" variant="outline" className="h-6 w-6" aria-label={`One more ${l.name}`} onClick={() => setQuantity(l.id, l.quantity + 1)}><Plus className="h-3 w-3" /></Button>
              </span>
            </li>
          ))}
        </ul>
        {total !== undefined && <p className="flex justify-between border-t border-border pt-2 text-sm font-semibold"><span>Total</span><span>{money(total, locale)}</span></p>}
        <Button asChild><Link href={orderHref}>Review order</Link></Button>
      </aside>
      <div className="fixed inset-x-0 bottom-0 z-40 flex items-center justify-between gap-3 border-t border-border bg-card px-4 py-3 shadow-lg xl:hidden">
        <p className="text-sm text-foreground" aria-live="polite">
          <span className="font-semibold">{count} {count === 1 ? "item" : "items"}</span>
          {total !== undefined && <> · {money(total, locale)}</>}
        </p>
        <Button asChild size="sm"><Link href={orderHref}>Review order</Link></Button>
      </div>
    </>
  )
}
