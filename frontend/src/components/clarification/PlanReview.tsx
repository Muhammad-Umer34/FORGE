// D:\FYP\FORGE-1\frontend\src\components\clarification\PlanReview.tsx
"use client";

// The plan summary (plan v2 step 8, D-204): a short overview first, then each part folded with a one-line summary
// (D-263), so the owner reads the plan in seconds and opens only what they want to check. The user approves it,
// asks for one change, or cancels. Once approved, the same view is shown read-only.

import { stepEyebrow } from "./steps";
import { useState } from "react";
import { PlanData, PlanDecision } from "@/types/request";
import { DataKeep } from "./DataKeep";

interface PlanReviewProps {
  plan: PlanData;
  approved: boolean;
  busy: boolean;
  error: string | null;
  onDecide: (decision: PlanDecision) => void;
  onStartOver: () => void;
  onRetry?: () => void;
}

/** One folded part of the plan: the title and a one-line summary; the details open on click. */
function Fold({ title, summary, children }: { title: string; summary: string; children: React.ReactNode }) {
  return (
    <details className="group border-t border-line">
      <summary className="flex cursor-pointer list-none items-baseline gap-3 py-4 [&::-webkit-details-marker]:hidden">
        <span className="text-[15px] font-medium text-ink">{title}</span>
        <span className="min-w-0 flex-1 truncate text-[13px] text-ink-muted">{summary}</span>
        <span aria-hidden className="text-[13px] text-ink-faint transition-transform duration-200 group-open:rotate-90">
          ›
        </span>
      </summary>
      <div className="pb-6">{children}</div>
    </details>
  );
}

function Tile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface px-4 py-3">
      <p className="text-[12px] font-medium text-ink-muted">{label}</p>
      <p className="mt-1 text-[18px] font-medium text-ink">{value}</p>
      <p className="mt-0.5 line-clamp-2 text-[12px] text-ink-faint">{detail}</p>
    </div>
  );
}

const linkButton = "text-[14px] font-medium text-ink-muted transition-colors duration-200 hover:text-ink";
const names = (items: string[], empty = "None") => (items.length ? items.join(", ") : empty);
// Plans saved before D-263 still carry raw placeholders such as {business_name}.
const plain = (text: string) => text.replace(/\{([a-z0-9_]+)\}/g, (_, key: string) => `your ${key.replace(/_/g, " ")}`);

export function PlanReview({ plan, approved, busy, error, onDecide, onStartOver, onRetry }: PlanReviewProps) {
  const failed = approved && plan.build?.status === "failed";
  const [editing, setEditing] = useState(false);
  const [changeText, setChangeText] = useState("");
  const [cancelArmed, setCancelArmed] = useState(false);

  // A refused change comes back in the box, so the owner can reword it instead of typing it again (D-263).
  const [shownRefusal, setShownRefusal] = useState<string | null>(null);
  if ((plan.refused_change ?? null) !== shownRefusal) {
    setShownRefusal(plan.refused_change ?? null);
    if (plan.refused_change) {
      setChangeText(plan.refused_change);
      setEditing(true);
    }
  }

  const tables = plan.data ?? [];
  const sent = tables.filter((t) => t.role === "submission").map((t) => t.label);
  const managed = tables.filter((t) => t.role !== "submission").map((t) => t.label);

  return (
    <section aria-labelledby="plan-title" className="animate-rise">
      <p className={`text-[13px] font-medium ${approved ? "text-positive" : "text-ember-strong"}`}>
        {approved ? stepEyebrow("build", "Your site") : stepEyebrow("plan")}
      </p>
      <h1
        id="plan-title"
        className="mt-3 font-display text-[2.3rem] leading-[1.05] tracking-[-0.01em] text-ink sm:text-[2.9rem]"
      >
        {approved ? "Your site plan is approved." : "Here's the plan for your site."}
      </h1>

      {plan.notice && (
        <p role="status" className="mt-6 rounded-lg border-l-2 border-ember bg-ember-soft/60 px-4 py-3 text-[14px] text-ink">
          {plan.notice}
        </p>
      )}

      {plan.hero_headline && (
        <div className="mt-8 rounded-2xl border border-line bg-surface px-6 py-5">
          <p className="text-[13px] font-medium text-ink-muted">Your welcome headline</p>
          <p className="mt-2 font-display text-[1.7rem] leading-tight text-ink">{plain(plan.hero_headline)}</p>
          {plan.hero_alternatives.length > 0 && (
            <p className="mt-2 text-[13px] text-ink-faint">Also considered: {plan.hero_alternatives.map(plain).join(" · ")}</p>
          )}
        </div>
      )}

      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Tile
          label="Pages"
          value={String(plan.pages.length)}
          detail={plan.pages.map((p) => p.title).join(", ")}
        />
        <Tile
          label="Visitors can send"
          value={sent.length ? String(sent.length) : "—"}
          detail={names(sent, "Visitors read about you")}
        />
        <Tile label="You manage" value={managed.length ? String(managed.length) : "—"} detail={names(managed)} />
        <Tile
          label="Details to add later"
          value={String(plan.details_needed.length)}
          detail="Your name, logo and contact details, after the build"
        />
      </div>

      <p className="mt-8 text-[13px] text-ink-muted">Open any part to check it.</p>
      <div className="mt-2 border-b border-line">
        <Fold
          title="Pages and sections"
          summary={`${plan.pages.length} ${plan.pages.length === 1 ? "page" : "pages"}: ${plan.pages.map((p) => p.title).join(" · ")}`}
        >
          <ul className="space-y-4">
            {plan.pages.map((page) => (
              <li key={page.route}>
                <p className="text-[15px] font-medium text-ink">
                  {page.title} <span className="font-mono text-[12px] text-ink-faint">{page.route}</span>
                </p>
                <p className="text-[13px] text-ink-muted">{page.sections.join(" · ")}</p>
              </li>
            ))}
          </ul>
          {plan.site_wide.length > 0 && (
            <p className="mt-4 text-[13px] text-ink-muted">On every page: {plan.site_wide.join(" · ")}</p>
          )}
        </Fold>

        {plan.custom_parts.length > 0 && (
          <Fold title="Built specially for you" summary={plan.custom_parts.map((p) => p.name).join(" · ")}>
            <ul className="space-y-2 text-[15px] text-ink">
              {plan.custom_parts.map((part) => (
                <li key={part.name}>
                  <span className="font-medium">{part.name}</span>
                  <span className="text-ink-muted"> · {part.purpose}</span>
                </li>
              ))}
            </ul>
          </Fold>
        )}

        {(plan.adjusted_parts ?? []).length > 0 && (
          <Fold title="Adjusted for you" summary={(plan.adjusted_parts ?? []).map((p) => p.name).join(" · ")}>
            <ul className="space-y-2 text-[15px] text-ink">
              {(plan.adjusted_parts ?? []).map((part) => (
                <li key={part.name + part.change}>
                  <span className="font-medium">{part.name}</span>
                  <span className="text-ink-muted"> · {part.change}</span>
                </li>
              ))}
            </ul>
          </Fold>
        )}

        {tables.length > 0 && (
          <Fold
            title="What your site will keep"
            summary={`${tables.map((t) => t.label).join(" · ")}${approved ? "" : " · add or remove fields here"}`}
          >
            <DataKeep
              tables={tables}
              types={plan.data_types ?? []}
              editsLeft={plan.data_edits_left ?? 0}
              canUndo={!!plan.can_undo_data_edit}
              readOnly={approved}
              busy={busy}
              onEdit={(edit) => onDecide({ decision: "data_edit", edit })}
            />
          </Fold>
        )}

        {plan.stored.length > 0 && (
          <Fold title="In your project dashboard" summary={plan.stored.map((v) => v.title).join(" · ")}>
            <ul className="space-y-2 text-[15px] text-ink">
              {plan.stored.map((view) => (
                <li key={view.title}>
                  <span className="font-medium">{view.title}</span>
                  <span className="text-ink-muted"> · {view.columns.join(", ")}</span>
                  {view.statuses.length > 0 && (
                    <span className="block text-[13px] text-ink-faint">{view.statuses.join(" → ")}</span>
                  )}
                </li>
              ))}
            </ul>
          </Fold>
        )}

        {plan.details_needed.length > 0 && (
          <Fold title="Details we'll ask you for" summary={`${plan.details_needed.length} details, after the build`}>
            <p className="text-[15px] text-ink">{plan.details_needed.join(", ")}</p>
          </Fold>
        )}

        {plan.not_built.length > 0 && (
          <Fold title="Not included" summary={plan.not_built.map((n) => n.asked).join(" · ")}>
            <ul className="space-y-1.5 text-[15px] text-ink">
              {plan.not_built.map((n) => (
                <li key={n.asked}>
                  {n.asked}
                  <span className="text-ink-muted"> · {n.alternative || n.reason}</span>
                </li>
              ))}
            </ul>
          </Fold>
        )}

        {plan.assumptions.length > 0 && (
          <Fold
            title="Choices we made for you"
            summary={`${plan.assumptions.length} ${plan.assumptions.length === 1 ? "choice" : "choices"}`}
          >
            <ul className="list-disc space-y-1 pl-5 text-[15px] text-ink">
              {plan.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </Fold>
        )}
      </div>

      {editing && (
        <div className="mt-6">
          <label htmlFor="plan-change" className="text-[13px] font-medium text-ink-muted">
            What should change?{plan.changes_left === 1 ? " (last change for this plan)" : ""}
          </label>
          <textarea
            id="plan-change"
            autoFocus
            rows={3}
            maxLength={500}
            value={changeText}
            disabled={busy}
            onChange={(e) => setChangeText(e.target.value)}
            placeholder="For example: use a photo grid instead of a slideshow."
            className="mt-2 block w-full resize-none rounded-lg border border-line bg-surface px-4 py-3 text-[15px] text-ink placeholder:text-ink-faint focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40"
          />
        </div>
      )}

      {error && (
        <p role="alert" className="mt-5 rounded-lg bg-alert-soft px-4 py-3 text-[14px] text-alert">
          {error}
        </p>
      )}

      {approved && plan.build?.parts && plan.build.parts.length > 0 && (
        // each part made for this site: built, or not finished and what shows instead (D-309)
        <div className="mt-6 rounded-xl border border-line bg-surface px-4 py-3">
          <p className="text-[12px] font-medium text-ink-muted">Parts made for your site</p>
          <ul className="mt-2 space-y-1.5 text-[14px] text-ink">
            {plan.build.parts.map((part) => (
              <li key={`${part.kind}-${part.name}`}>
                <span className="font-medium">{part.name}</span>
                {part.kind === "adapted" ? " (changed for you)" : ""}:{" "}
                {part.built ? "built" : <span className="text-alert">could not be finished. {part.reason}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="sticky bottom-0 z-10 -mx-5 mt-8 flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-line bg-paper/95 px-5 py-4 backdrop-blur-sm sm:-mx-8 sm:px-8">
        {failed ? (
          <>
            <div role="alert" className="w-full rounded-lg bg-alert-soft px-4 py-3 text-[14px] text-alert">
              <p className="font-medium">Your site could not be finished.</p>
              <p className="mt-1">{plan.build?.reason}</p>
              <p className="mt-1 text-[13px]">The team can see what went wrong. Your answers and plan are saved.</p>
            </div>
            {onRetry && (
              <button type="button" onClick={onRetry} disabled={busy} className="rounded-lg bg-ink px-5 py-2.5 text-[14px] font-medium text-paper transition-all duration-200 hover:bg-ember-strong active:translate-y-px disabled:cursor-not-allowed disabled:bg-surface-sunk disabled:text-ink-faint">
                Try again
              </button>
            )}
            <button type="button" onClick={onStartOver} className={`ml-auto ${linkButton}`}>
              Start over
            </button>
          </>
        ) : approved ? (
          <>
            <p className="text-[13px] text-ink-muted">
              Your site is built from this plan; its live preview is above. Change your text, photos and prices any time
              in <strong className="font-medium text-ink">Business details</strong>, and your rows in{" "}
              <strong className="font-medium text-ink">Site data</strong>, without rebuilding.
            </p>
            <button type="button" onClick={onStartOver} className={`ml-auto ${linkButton}`}>
              Start a new version
            </button>
          </>
        ) : editing ? (
          <>
            <button
              type="button"
              disabled={busy || changeText.trim().length === 0}
              onClick={() => onDecide({ decision: "change", change_text: changeText.trim() })}
              className="rounded-lg bg-ink px-5 py-2.5 text-[14px] font-medium text-paper transition-all duration-200 hover:bg-ember-strong active:translate-y-px disabled:cursor-not-allowed disabled:bg-surface-sunk disabled:text-ink-faint"
            >
              Apply change
            </button>
            <button type="button" disabled={busy} onClick={() => setEditing(false)} className={linkButton}>
              Back to plan
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              disabled={busy}
              onClick={() => onDecide({ decision: "approve" })}
              className="rounded-lg bg-ember px-5 py-2.5 text-[14px] font-medium text-paper transition-all duration-200 hover:bg-ember-strong active:translate-y-px disabled:opacity-50"
            >
              Approve plan
            </button>
            {plan.changes_left > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => setEditing(true)}
                className="rounded-lg border border-line px-4 py-2.5 text-[14px] font-medium text-ink transition-colors duration-200 hover:border-ink-faint hover:bg-surface"
              >
                Change something
              </button>
            )}
            <span className="ml-auto flex items-center gap-3">
              {cancelArmed ? (
                <>
                  <span className="text-[13px] text-ink-muted">Cancel this website?</span>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onDecide({ decision: "cancel" })}
                    className="text-[13px] font-medium text-alert hover:underline"
                  >
                    Yes, cancel
                  </button>
                  <button type="button" onClick={() => setCancelArmed(false)} className="text-[13px] font-medium text-ink-muted hover:text-ink">
                    Keep it
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setCancelArmed(true)}
                  className="text-[13px] font-medium text-ink-faint transition-colors duration-200 hover:text-ink"
                >
                  Cancel
                </button>
              )}
            </span>
          </>
        )}
      </div>
    </section>
  );
}
