"use client";

import { useState } from "react";
import { clock } from "@/lib/format";
import type { Activity } from "@/lib/types";

const RECENT = 6;

export function ActivityList({ items }: { items: Activity[] }) {
  const [showAll, setShowAll] = useState(false);
  if (items.length === 0) return null;
  const shown = showAll ? items : items.slice(-RECENT);

  return (
    <div>
      <ol aria-live="polite" aria-label="Latest steps" className="flex flex-col gap-1.5">
        {shown.map((item) => (
          <li key={item.seq} className="flex gap-3 text-sm">
            <span className="w-9 shrink-0 text-right font-mono text-muted">{clock(item.elapsed_s)}</span>
            <span className={`min-w-0 [overflow-wrap:anywhere] ${item.ok === false ? "text-bad" : "text-ink"}`}>{item.text}</span>
          </li>
        ))}
      </ol>
      {items.length > RECENT && (
        <button
          type="button"
          onClick={() => setShowAll(!showAll)}
          aria-expanded={showAll}
          className="mt-2 text-sm text-muted underline underline-offset-4 hover:text-ink"
        >
          {showAll ? "Show only the latest steps" : `Show all ${items.length} steps`}
        </button>
      )}
    </div>
  );
}
