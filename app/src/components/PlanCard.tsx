"use client";

import { useState } from "react";
import type { Plan } from "@/lib/types";
import { Button } from "./ui";

const SHOWN_TESTS = 4;
const COLOURS = ["background", "primary", "secondary", "accent", "foreground"] as const;
const COUNT = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"];

const count = (n: number, word: string) => `${COUNT[n] ?? n} ${word}${n === 1 ? "" : "s"}`;

/** Black or white, whichever is easier to read on this "#rrggbb" colour. */
function textOn(colour: string): string {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(colour.slice(at, at + 2), 16));
  return r * 0.299 + g * 0.587 + b * 0.114 > 150 ? "#000" : "#fff";
}

/** A small sample of the planned site in its own colours and fonts, with the whole palette underneath. */
function LookSample({ plan }: { plan: Plan }) {
  const { look } = plan;
  const page = plan.pages[0];
  return (
    <div className="overflow-hidden rounded-xl border border-line">
      <div
        aria-hidden
        className="p-5.5"
        style={{ background: look.background, color: look.foreground, fontFamily: `"${look.body_font}", var(--font-sans)` }}
      >
        <p className="text-[26px] leading-tight font-semibold" style={{ fontFamily: `"${look.heading_font}", var(--font-sans)` }}>
          {page?.title}
        </p>
        <p className="mt-2 line-clamp-2 text-[15px]">{look.tone}</p>
        <span
          className="mt-3.5 inline-block rounded-md px-4.5 py-2 text-[15px]"
          style={{ background: look.primary, color: textOn(look.primary) }}
        >
          Button
        </span>
      </div>
      <ul aria-label="Colours" className="flex h-10 border-t border-line">
        {COLOURS.map((name) => (
          <li key={name} title={`${name}: ${look[name]}`} className="flex-1 first:flex-2" style={{ background: look[name] }}>
            <span className="sr-only">
              {name} <span>{look[name]}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** What was learned from the website the owner gave, and what will be different. */
function FromTheSite({ site }: { site: NonNullable<Plan["reference"]> }) {
  const lists = [
    { title: "What FORGE follows", items: site.took },
    { title: "What will be yours", items: site.yours },
    { title: "Features it has", items: site.features },
    { title: "What FORGE could not see", items: site.unseen },
  ].filter((list) => list.items.length > 0);
  return (
    <div>
      <h3 className="text-lg font-bold">From the site you gave</h3>
      <p className="mb-3 text-[15px] break-all text-muted">{site.address}</p>
      <div className="grid gap-x-12 gap-y-5 @2xl:grid-cols-2">
        {lists.map((list) => (
          <div key={list.title}>
            <h4 className="mb-1 font-semibold">{list.title}</h4>
            <ul className="list-disc pl-5">
              {list.items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}

export function PlanCard({
  plan,
  changesLeft,
  busy,
  onDecide,
}: {
  plan: Plan;
  /** 0 means asking for a change is no longer possible. */
  changesLeft: number;
  busy: boolean;
  onDecide: (approved: boolean, change: string) => void;
}) {
  const [asking, setAsking] = useState(false);
  const [change, setChange] = useState("");
  const [allTests, setAllTests] = useState(false);
  const only = plan.pages.length === 1 ? plan.pages[0] : null;
  const tests = allTests ? plan.tests : plan.tests.slice(0, SHOWN_TESTS);

  return (
    <section className="flex flex-col gap-6.5">
      <div>
        <h2 className="text-xl font-bold tracking-tight @xl:text-[28px] @xl:leading-tight">Here is the plan</h2>
        <p className="mt-1 text-muted">Nothing is built until you approve it.</p>
      </div>

      <div className="grid gap-x-12 gap-y-7 @2xl:grid-cols-2">
        <div>
          <h3 className="mb-2 text-lg font-bold">
            {only ? `One page, ${count(only.sections.length, "section").toLowerCase()}` : count(plan.pages.length, "page")}
          </h3>
          {only && <p className="mb-2.5 text-[15px] text-muted">{only.purpose}</p>}
          <ul className="border-t border-line">
            {only
              ? only.sections.map((section) => (
                  <li key={section} className="border-b border-line py-2.5 font-semibold">
                    {section}
                  </li>
                ))
              : plan.pages.map((page) => (
                  <li key={page.route} className="border-b border-line py-2.5">
                    <p className="font-semibold">
                      {page.title} <span className="font-mono text-sm font-normal text-muted">{page.route}</span>
                    </p>
                    <p className="text-[15px] text-muted">{page.purpose}</p>
                    {page.sections.length > 0 && <p className="text-[15px] text-muted">{page.sections.join(", ")}</p>}
                    {page.added && (
                      <p className="text-[15px]">
                        <span className="font-semibold">Added by FORGE.</span> {page.reason}
                      </p>
                    )}
                  </li>
                ))}
          </ul>
        </div>
        <div>
          <h3 className="mb-2 text-lg font-bold">The look</h3>
          <LookSample plan={plan} />
          <p className="mt-2.5 text-[15px] text-muted">
            {plan.look.heading_font === plan.look.body_font
              ? `${plan.look.heading_font} for headings and text.`
              : `${plan.look.heading_font} for headings, ${plan.look.body_font} for text.`}{" "}
            {plan.look.tone}
          </p>
        </div>
      </div>

      {plan.reference && <FromTheSite site={plan.reference} />}

      {plan.data && plan.data.length > 0 && (
        <div>
          <h3 className="mb-2 text-lg font-bold">Who can see and change the data</h3>
          <ul className="list-disc pl-5">
            {plan.data.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
        </div>
      )}

      {plan.tests.length > 0 && (
        <div>
          <h3 className="mb-2 text-lg font-bold">How we will check it</h3>
          <ul className="list-disc pl-5">
            {tests.map((test) => (
              <li key={test}>{test}</li>
            ))}
          </ul>
          {plan.tests.length > SHOWN_TESTS && (
            <button
              type="button"
              onClick={() => setAllTests(!allTests)}
              aria-expanded={allTests}
              className="plain-button underline underline-offset-4"
            >
              {allTests ? "Show fewer checks" : `Show all ${plan.tests.length} checks`}
            </button>
          )}
        </div>
      )}

      {asking ? (
        <form
          className="border-t border-line pt-5.5"
          onSubmit={(event) => {
            event.preventDefault();
            if (change.trim()) onDecide(false, change.trim());
          }}
        >
          <label htmlFor="plan-change" className="mb-1.5 block font-semibold">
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
        <div className="flex flex-wrap items-center gap-3 border-t border-line pt-5.5">
          <Button variant="primary" busy={busy} onClick={() => onDecide(true, "")}>
            Approve and build
          </Button>
          {changesLeft > 0 && (
            <Button disabled={busy} onClick={() => setAsking(true)}>
              Ask for a change
            </Button>
          )}
          <p className="text-[15px] text-muted">
            {changesLeft > 0
              ? "You can change the plan once."
              : "You already changed this plan once. Approve it, or stop this build and describe your site again."}
          </p>
        </div>
      )}
    </section>
  );
}
