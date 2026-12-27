"use client";

import { Check, X } from "lucide-react";
import { useState } from "react";
import { clock } from "@/lib/format";
import type { Activity } from "@/lib/types";

const RECENT = 6;

/** What the team has done so far. While `live`, the newest line is the one being worked on. */
export function ActivityList({ items, live }: { items: Activity[]; live: boolean }) {
  const [showAll, setShowAll] = useState(false);
  if (items.length === 0) return null;
  const shown = showAll ? items : items.slice(-RECENT);
  const newest = items[items.length - 1];

  return (
    <div>
      <ol aria-live="polite" aria-label="Latest steps" className="border-t border-line">
        {shown.map((item) => {
          const now = live && item === newest;
          return (
            <li
              key={item.seq}
              className={`flex items-start gap-3 border-b border-line py-2.5 text-[15px] @xl:gap-3.5 @xl:py-3 @xl:text-base ${now ? "font-semibold" : ""}`}
            >
              <span aria-hidden className="grid h-6 w-5 shrink-0 place-items-center">
                {now ? (
                  <span className="size-4.5 rounded-full border-5 border-ember" />
                ) : item.ok === false ? (
                  <X className="size-4.5 text-bad" />
                ) : (
                  <Check className="size-4.5 text-ok" />
                )}
              </span>
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{item.text}</span>
              <span className="font-mono text-sm leading-6 font-normal text-muted">{clock(item.elapsed_s)}</span>
            </li>
          );
        })}
      </ol>
      {items.length > RECENT && (
        <button
          type="button"
          onClick={() => setShowAll(!showAll)}
          aria-expanded={showAll}
          className="plain-button underline underline-offset-4"
        >
          {showAll ? "Show only the latest steps" : `Show all ${items.length} steps`}
        </button>
      )}
    </div>
  );
}
