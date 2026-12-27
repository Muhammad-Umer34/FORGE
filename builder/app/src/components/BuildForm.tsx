"use client";

import { useState, type FormEvent } from "react";
import { api, errorText } from "@/lib/api";
import type { BuildMode } from "@/lib/types";
import { Button, ErrorNote } from "./ui";

const EXAMPLES = [
  {
    label: "Bakery landing page",
    text: "A landing page for a small neighbourhood bakery called Golden Crust, with a menu of breads and pastries, opening hours, a map section and a contact form. Warm and friendly.",
  },
  {
    label: "Portfolio",
    text: "A personal portfolio for a freelance photographer, with a gallery of projects, an about page and a contact page. Clean and minimal.",
  },
  {
    label: "To-do app",
    text: "A simple to-do app where I can add tasks, mark them as done, filter by all, active and done, and delete them. Tasks should still be there after I reload the page.",
  },
  {
    label: "Event page",
    text: "A page for a one-day design conference, with the schedule, the speakers, ticket prices and a sign-up form.",
  },
];

const MODES: { value: BuildMode; title: string; text: string }[] = [
  {
    value: "full",
    title: "Full team (recommended)",
    text: "Plans the site with you, builds it, tests it in a real browser and reviews it. About 2 to 4 minutes.",
  },
  {
    value: "quick",
    title: "Quick build",
    text: "The builder alone, with no plan, tests or review. About 1 minute.",
  },
];

export function BuildForm({
  buildsLeft,
  blocked,
  onCreated,
}: {
  buildsLeft: number | null;
  /** Builds cannot start (the reason is shown in the banner at the top of the page). */
  blocked: boolean;
  onCreated: (projectId: string) => void;
}) {
  const [message, setMessage] = useState("");
  const [mode, setMode] = useState<BuildMode>("full");
  const [questions, setQuestions] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const reason = blocked
    ? "Builds cannot start right now. See the message at the top of this page."
    : buildsLeft === 0
      ? "You have used all of your builds for today. You can build again tomorrow."
      : !message.trim()
        ? "Describe your site above to turn this button on."
        : "";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (reason) return;
    setBusy(true);
    setError("");
    try {
      const created = await api.createProject({
        message: message.trim(),
        mode,
        questions: mode === "full" && questions,
      });
      onCreated(created.project.id);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="card flex flex-col gap-6 p-5 sm:p-7">
      <div>
        <label htmlFor="describe" className="sr-only">
          Describe the website you want
        </label>
        <textarea
          id="describe"
          rows={5}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Describe your site in your own words. What is it for, what pages or sections should it have, and how should it feel?"
          aria-describedby="describe-privacy"
          className="field resize-y text-base"
        />
        <p id="describe-privacy" className="hint mt-2">
          Use made-up details only. Do not type real personal data such as a real address, phone number or password:
          what you write is sent to an AI service.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="hint">Or start from an example:</span>
          {EXAMPLES.map((example) => (
            <button
              key={example.label}
              type="button"
              onClick={() => setMessage(example.text)}
              className="rounded-full border border-line bg-paper px-3 py-1 text-sm hover:border-ember hover:bg-ember-soft"
            >
              {example.label}
            </button>
          ))}
        </div>
      </div>

      <fieldset>
        <legend className="mb-2 font-semibold">How should it be built?</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          {MODES.map((option) => (
            <label
              key={option.value}
              className="flex cursor-pointer gap-3 rounded-xl border border-line bg-white p-4 has-[:checked]:border-ember has-[:checked]:bg-ember-soft has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ember-deep"
            >
              <input
                type="radio"
                name="mode"
                value={option.value}
                checked={mode === option.value}
                onChange={() => setMode(option.value)}
                className="mt-1 size-4 accent-ember-deep outline-none"
              />
              <span>
                <span className="block font-medium">{option.title}</span>
                <span className="hint mt-0.5 block">{option.text}</span>
              </span>
            </label>
          ))}
        </div>

        {mode === "full" && (
          <label className="mt-4 flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              checked={questions}
              onChange={(e) => setQuestions(e.target.checked)}
              className="mt-1 size-4 accent-ember-deep"
            />
            <span>
              <span className="block font-medium">Ask me a few questions first</span>
              <span className="hint block">Better results. Turn off to go straight to the plan.</span>
            </span>
          </label>
        )}
      </fieldset>

      <ErrorNote>{error}</ErrorNote>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button
          type="submit"
          variant="primary"
          busy={busy}
          disabled={Boolean(reason)}
          aria-describedby="build-note"
          className="!px-6 !py-3 text-base"
        >
          {busy ? "Starting your build..." : "Build my site"}
        </Button>
        <p id="build-note" className="hint">
          {reason || "You can stop the build or ask for changes at any time."}
        </p>
      </div>
    </form>
  );
}
