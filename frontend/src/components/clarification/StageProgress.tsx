"use client";

// What FORGE is doing right now (D-451). It never invents steps: it shows the backend's real progress events
// (shared contract 6.3) when they arrive, and until then one honest line with the time so far.

import { useEffect, useState } from "react";

export type StageKind = "start" | "cancel" | "message" | "confirm" | "restore" | "theme" | "plan" | "approve";

// One honest sentence per kind of wait; no rotating guesses about which internal step is running.
const WAITING: Record<StageKind, string> = {
  start: "Reading your request",
  cancel: "Stopping this request",
  message: "FORGE is reading your message",
  confirm: "Planning your site",
  plan: "Updating your plan",
  approve: "Starting the build",
  restore: "Opening your project",
  theme: "Reading the colours and fonts",
};

// Only the long waits get an estimate; short ones would make the estimate itself the slowest-looking thing.
const EXPECTED: Partial<Record<StageKind, string>> = {
  confirm: "This usually takes under a minute.",
  plan: "This usually takes under a minute.",
  approve: "Building usually takes 1 to 3 minutes.",
};

export interface StageStep {
  label: string;
  done?: number;
  total?: number;
}

function elapsed(seconds: number): string {
  const m = Math.floor(seconds / 60);
  return `${m > 0 ? `${m} min ` : ""}${seconds % 60} s`;
}

export function StageProgress({ kind, step }: { kind: StageKind; step?: StageStep | null }) {
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    const clock = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(clock);
  }, []);

  const label = step?.label ?? WAITING[kind];
  const counted = step?.total ? ` (${Math.min((step.done ?? 0) + 1, step.total)} of ${step.total})` : "";
  const share = step?.total ? Math.min(1, (step.done ?? 0) / step.total) : null;

  return (
    <div role="status" aria-live="polite" className="sticky top-3 z-30 mb-8 rounded-lg border border-line bg-paper/95 px-4 py-3 text-[14px] text-ink-muted shadow-sm backdrop-blur-sm">
      <div className="flex flex-wrap items-center gap-3">
        <span aria-hidden="true" className="flex gap-1">
          {[0, 1, 2].map((i) => (
            <span key={i} className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-ember" style={{ animationDelay: `${i * 180}ms` }} />
          ))}
        </span>
        <span key={label} className="animate-rise text-ink">{label}{counted}…</span>
        {seconds >= 5 && (
          <span className="text-ink-faint">
            {elapsed(seconds)}.{!step && EXPECTED[kind] ? ` ${EXPECTED[kind]}` : ""}
          </span>
        )}
      </div>
      {share !== null && (
        <div aria-hidden="true" className="mt-2 h-1 overflow-hidden rounded-full bg-surface-sunk">
          <div className="h-full rounded-full bg-ember transition-[width] duration-500" style={{ width: `${Math.round(share * 100)}%` }} />
        </div>
      )}
    </div>
  );
}
