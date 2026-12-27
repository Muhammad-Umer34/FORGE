"use client";

import { useState } from "react";
import type { Plan } from "@/lib/types";
import { Button } from "./ui";

const SHOWN_TESTS = 4;
const COLOURS = ["primary", "secondary", "accent", "background", "foreground"] as const;

export function PlanCard({
  plan,
  changesLeft,
  busy,
  onDecide,
  onStop,
}: {
  plan: Plan;
  /** 0 means asking for a change is no longer possible. */
  changesLeft: number;
  busy: boolean;
  onDecide: (approved: boolean, change: string) => void;
  onStop: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const [change, setChange] = useState("");
  const [allTests, setAllTests] = useState(false);
  const tests = allTests ? plan.tests : plan.tests.slice(0, SHOWN_TESTS);

  return (
    <div className="rounded-xl border border-warn/40 bg-warn-soft/60 p-4">
      <h3 className="font-semibold">Here is the plan</h3>
      <p className="hint">Nothing is built until you approve it.</p>

      <h4 className="mt-4 text-sm font-semibold">Pages</h4>
      <ul className="mt-2 flex flex-col gap-2">
        {plan.pages.map((page) => (
          <li key={page.route} className="rounded-lg border border-line bg-white p-3">
            <p className="font-medium">
              {page.title} <span className="font-mono text-sm font-normal text-muted">{page.route}</span>
            </p>
            <p className="text-sm text-muted">{page.purpose}</p>
            {page.sections.length > 0 && (
              <ul aria-label={`Sections of ${page.title}`} className="mt-2 flex flex-wrap gap-1.5">
                {page.sections.map((section) => (
                  <li key={section} className="rounded-md bg-paper px-2 py-0.5 text-xs text-muted">
                    {section}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>

      <h4 className="mt-4 text-sm font-semibold">The look</h4>
      <div className="mt-2 rounded-lg border border-line bg-white p-3 text-sm">
        <ul className="flex flex-wrap gap-x-4 gap-y-2">
          {COLOURS.map((name) => (
            <li key={name} className="flex items-center gap-2">
              <span aria-hidden className="size-6 rounded-md border border-line" style={{ background: plan.look[name] }} />
              <span>
                <span className="block capitalize">{name}</span>
                <span className="block font-mono text-xs text-muted">{plan.look[name]}</span>
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-3">
          <span className="text-muted">Headings:</span> {plan.look.heading_font}
          <span className="ml-4 text-muted">Text:</span> {plan.look.body_font}
        </p>
        <p>
          <span className="text-muted">Tone:</span> {plan.look.tone}
        </p>
      </div>

      {plan.data && plan.data.length > 0 && (
        <>
          <h4 className="mt-4 text-sm font-semibold">Who can see and change the data</h4>
          <ul className="mt-2 list-disc pl-5 text-sm">
            {plan.data.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
        </>
      )}

      {plan.tests.length > 0 && (
        <>
          <h4 className="mt-4 text-sm font-semibold">How it will be checked</h4>
          <ul className="mt-2 list-disc pl-5 text-sm">
            {tests.map((test) => (
              <li key={test}>{test}</li>
            ))}
          </ul>
          {plan.tests.length > SHOWN_TESTS && (
            <button
              type="button"
              onClick={() => setAllTests(!allTests)}
              aria-expanded={allTests}
              className="mt-1 text-sm text-muted underline underline-offset-4 hover:text-ink"
            >
              {allTests ? "Show fewer checks" : `Show all ${plan.tests.length} checks`}
            </button>
          )}
        </>
      )}

      {asking ? (
        <form
          className="mt-5"
          onSubmit={(event) => {
            event.preventDefault();
            if (change.trim()) onDecide(false, change.trim());
          }}
        >
          <label htmlFor="plan-change" className="mb-1.5 block font-medium">
            What should change?
          </label>
          <textarea
            id="plan-change"
            rows={3}
            autoFocus
            value={change}
            onChange={(e) => setChange(e.target.value)}
            placeholder="For example: add a pricing page, and use a darker colour scheme."
            className="field"
          />
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Button type="submit" variant="primary" busy={busy} disabled={!change.trim()} aria-describedby="change-note">
              Send
            </Button>
            <Button disabled={busy} onClick={() => setAsking(false)}>
              Back to the plan
            </Button>
          </div>
          <p id="change-note" className="hint mt-2">
            {change.trim()
              ? "The team will update the plan and show it to you again. You can ask for a change once."
              : "Write what should change to turn the Send button on."}
          </p>
        </form>
      ) : (
        <>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button variant="primary" busy={busy} onClick={() => onDecide(true, "")}>
              Approve and build
            </Button>
            {changesLeft > 0 && (
              <Button disabled={busy} onClick={() => setAsking(true)}>
                Ask for a change
              </Button>
            )}
            <Button variant="quiet" disabled={busy} onClick={onStop} className="ml-auto text-sm">
              Stop this build
            </Button>
          </div>
          {changesLeft === 0 && (
            <p className="hint mt-2">
              This plan was already changed once. Approve it to build, or stop this build and start again with a new
              description.
            </p>
          )}
        </>
      )}
    </div>
  );
}
