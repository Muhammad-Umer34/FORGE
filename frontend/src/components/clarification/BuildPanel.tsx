"use client";

import Link from "next/link";
import { BuildEvent, FrontendInput, PreviewStatus } from "@/services/requests";
import { useEffect, useState, useSyncExternalStore } from "react";
import { ApiError } from "@/services/client";
import { downloadSite } from "@/services/projects";

/** The frontend agent at work (D-240): its progress, what it received from the plan, and the live site. The
 *  preview is FORGE's dev server; it updates itself over its own WebSocket as the agent writes each page. */
// How often a shown preview is checked while the page is visible (D-470).
const CHECK_EVERY_MS = 30_000;

/** Why the preview is not running, in the owner's words. */
export function asleepText(stopped: PreviewStatus["stopped"]): string {
  return stopped === "too_many_previews"
    ? "Your preview went to sleep because another site was opened. Wake it to see your site again."
    : "Your preview is not running (FORGE was restarted). Wake it to see your site again.";
}

export function BuildPanel({ events, running, detailsHref, projectId, onWake, onCheck }: {
  events: BuildEvent[]; running: boolean; detailsHref?: string; projectId?: string;
  onWake?: () => Promise<void>;   // starts the preview again when it went to sleep (D-454)
  onCheck?: () => Promise<PreviewStatus>;   // whether the preview still runs (D-470)
}) {
  const [download, setDownload] = useState<string | null>(null);
  const [waking, setWaking] = useState(false);
  const [asleep, setAsleep] = useState<PreviewStatus["stopped"] | null>(null);
  // The developer log is for the FORGE team only: shown with ?debug=1 in the address (D-453).
  const debug = useSyncExternalStore(
    () => () => {},
    () => new URLSearchParams(window.location.search).has("debug"),
    () => false,
  );
  const input = events.find((e) => e.input)?.input;
  const url = [...events].reverse().find((e) => e.url)?.url;
  const lines = events.filter((e) => e.message);
  // The data and frontend agents run side by side (D-253), so their lines come interleaved: one list per agent.

  // A shown preview is checked now, every half minute and whenever the tab comes back, so an asleep one says so
  // instead of showing a blank frame. A check that fails changes nothing.
  useEffect(() => {
    if (!url || running || !onCheck) return;
    let active = true;
    const check = () => {
      if (document.visibilityState !== "visible") return;
      onCheck().then((s) => { if (active) setAsleep(s.running ? null : s.stopped ?? "not_running"); }).catch(() => {});
    };
    check();
    const timer = window.setInterval(check, CHECK_EVERY_MS);
    document.addEventListener("visibilitychange", check);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [url, running, onCheck]);

  const wake = async () => {
    if (!onWake) return;
    setWaking(true);
    try {
      await onWake();
      setAsleep(null);
    } finally {
      setWaking(false);
    }
  };
  const groups = GROUPS.map((g) => ({ ...g, lines: lines.filter((e) => (e.agent ?? "frontend") === g.agent) }))
    .filter((g) => g.lines.length);

  return (
    <section aria-label="Building your site" className="mb-10 space-y-6">
      <FriendlySteps lines={lines} running={running} />

      {debug && <details className="rounded-xl border border-line bg-surface/60 px-4 py-3 text-[14px]">
        <summary className="cursor-pointer font-medium text-ink-muted">Technical details (for the FORGE team)</summary>
        <div aria-live="off" className="mt-3 grid gap-5 sm:grid-cols-2">
          {groups.map((g) => (
            <div key={g.agent}>
              <h3 className="text-[12px] font-medium uppercase tracking-wide text-ink-faint">{g.title}</h3>
              <ol aria-label={`${g.title} progress`} className="mt-1.5 space-y-1 text-[13px] text-ink-muted">
                {g.lines.map((e, i) => (
                  <li key={i}>{e.message}</li>
                ))}
              </ol>
            </div>
          ))}
        </div>
        {input && <div className="mt-4"><AgentInput input={input} /></div>}
      </details>}

      {detailsHref && !running && lines.some((e) => e.message === "Your site is ready") && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-surface px-5 py-4">
          <p className="text-[15px] text-ink">
            Your site shows samples. Add your name, logo, phone and photos to make it yours.
          </p>
          <span className="flex flex-wrap items-center gap-3">
            {projectId && (
              <button type="button" disabled={download === "Preparing…"}
                      className="rounded-lg border border-line px-4 py-2 text-[14px] font-medium text-ink hover:bg-paper disabled:opacity-60"
                      onClick={async () => {
                        setDownload("Preparing…");
                        try {
                          window.location.href = (await downloadSite(projectId)).url;
                          setDownload(null);
                        } catch (e) {
                          setDownload(e instanceof ApiError ? e.message : "The download could not be made.");
                        }
                      }}>
                {download === "Preparing…" ? "Preparing…" : "Download the code (for a developer)"}
              </button>
            )}
            <Link href={detailsHref}
                  className="rounded-lg bg-ink px-4 py-2 text-[14px] font-medium text-paper hover:bg-ember-strong">
              Add your business details
            </Link>
          </span>
          {download && download !== "Preparing…" && (
            <p role="alert" className="w-full text-[13px] text-alert">{download}</p>
          )}
        </div>
      )}

      {url && (
        <div className="relative left-1/2 w-[min(1280px,calc(100vw-2rem))] -translate-x-1/2 space-y-2">
          <div className="flex items-center justify-between gap-4 text-[14px]">
            <p className="font-medium text-ink">Live preview</p>
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              className="font-medium text-ember-strong underline-offset-2 hover:underline"
            >
              Open in a new tab
            </a>
          </div>
          <iframe
            src={url}
            title="Live preview of your site"
            // the site is our own code but may hold model-written parts: keep it away from the studio's page
            sandbox="allow-scripts allow-forms allow-same-origin allow-popups"
            className="h-[80vh] w-full rounded-xl border border-line bg-white shadow-sm"
          />
          {onWake && !running && asleep && (
            <div role="status" className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-ember-soft px-4 py-3 text-[14px] text-ink">
              <span>{asleepText(asleep)}</span>
              <button type="button" disabled={waking} onClick={wake}
                      className="rounded-full bg-ember px-4 py-1.5 font-medium text-white disabled:opacity-50">
                {waking ? "Waking it…" : "Wake it"}
              </button>
            </div>
          )}
          {onWake && !running && !asleep && (
            <p className="mt-2 text-[13px] text-ink-muted">
              Preview blank or not loading? It may have gone to sleep.{" "}
              <button type="button" disabled={waking} onClick={wake}
                      className="font-medium text-ember-strong underline-offset-2 hover:underline disabled:opacity-50">
                {waking ? "Waking it…" : "Wake it"}
              </button>
            </p>
          )}
        </div>
      )}
    </section>
  );
}

/** Four plain steps instead of a developer log (friend test E1). A step is done when the one after it has started
 *  (the data and the pages are built side by side, so both finish when the joining starts). */
function FriendlySteps({ lines, running }: { lines: BuildEvent[]; running: boolean }) {
  const joined = lines.some((e) => e.agent === "integration");
  const ready = lines.some((e) => e.message === "Your site is ready");
  const stopped = lines.some((e) => /^Stopped/.test(e.message ?? ""));
  const steps = [
    { label: "Designing your pages", started: lines.length > 0, done: joined || ready },
    { label: "Setting up where your orders and bookings are saved", started: lines.some((e) => e.agent === "database" || e.agent === "backend"), done: joined || ready },
    { label: "Joining everything and testing your forms", started: joined, done: ready || stopped },
    { label: "Your site is ready", started: ready, done: ready },
  ];
  return (
    <ol aria-live="polite" aria-label="Build progress" className="space-y-2 text-[15px]">
      {steps.map((st, i) => {
        const failed = stopped && st.started && !st.done;
        const active = running && st.started && !st.done && !failed;
        return (
          <li key={i} className={st.done || active ? "text-ink" : failed ? "text-alert" : "text-ink-faint"}>
            <span aria-hidden="true" className="mr-2 inline-block w-4">{failed ? "✕" : st.done ? "✓" : active ? "…" : "○"}</span>
            {st.label}
            <span className="sr-only">{failed ? " (stopped)" : st.done ? " (done)" : active ? " (in progress)" : " (not started)"}</span>
          </li>
        );
      })}
    </ol>
  );
}

const GROUPS = [
  { agent: "database", title: "Database" },
  { agent: "backend", title: "Backend" },
  { agent: "frontend", title: "Frontend" },
  { agent: "integration", title: "Integration" },
];

function AgentInput({ input }: { input: FrontendInput }) {
  const sections = input.pages.reduce((n, p) => n + p.sections.length, 0);
  return (
    <details className="rounded-xl border border-line bg-surface/60 px-4 py-3 text-[14px]">
      <summary className="cursor-pointer font-medium text-ink">
        What the frontend agent received: {input.pages.length} pages, {sections} sections, {input.texts} texts
      </summary>
      <div className="mt-3 grid gap-4 sm:grid-cols-2">
        <div>
          <p className="mb-1 font-medium text-ink">Pages and sections</p>
          <ul className="space-y-2 text-ink-muted">
            {input.pages.map((p) => (
              <li key={p.route}>
                <span className="text-ink">{p.title}</span> <code className="text-[12px]">{p.route}</code>
                <ul className="ml-4 list-disc">
                  {p.sections.map((s) => (
                    <li key={s.section}>
                      {s.component}
                      {s.variant ? ` (${s.variant})` : ""}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
        <div className="space-y-3 text-ink-muted">
          <div>
            <p className="mb-1 font-medium text-ink">Design direction</p>
            <ul>
              {Object.entries(input.direction).map(([k, v]) => (
                <li key={k}>
                  {k.replace(/_/g, " ")}: <span className="text-ink">{String(v)}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <p className="mb-1 font-medium text-ink">Theme</p>
            <p className="flex items-center gap-2">
              {input.theme.primary && (
                <span
                  aria-hidden
                  className="inline-block h-4 w-4 rounded-full border border-line"
                  style={{ background: input.theme.primary }}
                />
              )}
              {input.theme.fonts?.heading ?? "Inter"} / {input.theme.fonts?.body ?? "Inter"}, {input.theme.mode ?? "light"}
            </p>
          </div>
          <p>Site-wide: {input.site_wide.join(", ")}</p>
          <p>{input.content_fields} business details (sample content until the owner fills them)</p>
        </div>
      </div>
    </details>
  );
}
