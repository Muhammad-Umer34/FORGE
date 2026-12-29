"use client";

import { useRef, useState, type FormEvent } from "react";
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
    title: "Full team",
    text: "2 to 4 min",
  },
  {
    value: "quick",
    title: "Quick build",
    text: "1 min, no plan or tests",
  },
];

export function BuildForm({
  buildsLeft,
  quickBuild,
  links,
  blocked,
  onCreated,
}: {
  buildsLeft: number | null;
  /** Offer the quick build next to the full team. */
  quickBuild: boolean;
  /** Offer the "Website to follow" field. */
  links: boolean;
  /** Builds cannot start (the reason is shown in the banner at the top of the page). */
  blocked: boolean;
  onCreated: (projectId: string) => void;
}) {
  const [message, setMessage] = useState("");
  const [link, setLink] = useState("");
  const [mode, setMode] = useState<BuildMode>("full");
  const [questions, setQuestions] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const box = useRef<HTMLTextAreaElement>(null);
  const reason = blocked
    ? "Builds cannot start right now. See the message at the top of this page."
    : buildsLeft === 0
      ? "You have used all of your builds for today. You can build again tomorrow."
      : "";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (reason) return;
    const follow = links && mode === "full" ? link.trim() : "";
    if (!message.trim() && !follow) {
      setError("Describe your site first, or pick an example.");
      box.current?.focus();
      return;
    }
    setBusy(true);
    setError("");
    try {
      const created = await api.createProject({
        // The server looks for this line (FIELD in lib/capture/__init__.py).
        message: [message.trim(), follow && `Website to follow: ${follow}`].filter(Boolean).join("\n\n"),
        mode,
        questions: mode === "full" && questions,
      });
      // Next keeps this page as it was left, so clear it for the next visit.
      setMessage("");
      setLink("");
      onCreated(created.project.id);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-5.5">
      <div className="flex flex-col gap-3.5 rounded-[14px] border border-edge bg-white p-5 shadow-box focus-within:border-ink">
        <label htmlFor="describe" className="font-semibold">
          Describe it in your own words
        </label>
        <textarea
          ref={box}
          id="describe"
          rows={4}
          maxLength={4000}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="What is it for, which pages or sections should it have, and how should it feel?"
          aria-describedby="describe-privacy"
          className="field-sizing-content max-h-[50vh] min-h-28 w-full resize-none text-lg leading-[1.55] outline-none placeholder:text-muted"
        />
        {links && mode === "full" && (
          <div className="border-t border-line pt-3.5">
            <label htmlFor="follow" className="mb-1.5 block font-semibold">
              Website to follow <span className="font-normal text-muted">(optional)</span>
            </label>
            <input
              id="follow"
              type="text"
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              maxLength={300}
              pattern="\s*\S+\s*"
              title="One web address, without spaces"
              value={link}
              onChange={(e) => setLink(e.target.value)}
              placeholder="www.example.com"
              aria-describedby="follow-note"
              className="field"
            />
            <p id="follow-note" className="hint mt-1.5">
              FORGE opens this site and follows its layout and style. The words, photos, name and logo will be yours.
            </p>
          </div>
        )}
        <ErrorNote>{error}</ErrorNote>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-t border-line pt-3.5">
          {quickBuild ? (
            <fieldset className="flex flex-wrap gap-x-6 gap-y-1">
              <legend className="sr-only">How should it be built?</legend>
              {MODES.map((option) => (
                <label key={option.value} className="flex min-h-8 cursor-pointer items-center gap-2.5">
                  <input
                    type="radio"
                    name="mode"
                    value={option.value}
                    checked={mode === option.value}
                    onChange={() => setMode(option.value)}
                    className="size-4.5"
                  />
                  <span>
                    <span className="font-semibold">{option.title}</span> <span className="text-muted">{option.text}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          ) : (
            <p className="text-muted">{links && link.trim() ? "Takes about 10 minutes" : "Takes 2 to 4 minutes"}</p>
          )}
          {mode === "full" && (
            <label className="flex min-h-8 cursor-pointer items-center gap-2.5">
              <input type="checkbox" checked={questions} onChange={(e) => setQuestions(e.target.checked)} className="size-4.5" />
              Ask me a few questions first
            </label>
          )}
          <Button
            type="submit"
            variant="primary"
            busy={busy}
            disabled={Boolean(reason)}
            aria-describedby={reason ? "build-note" : undefined}
            className="ml-auto !px-7.5"
          >
            {busy ? "Starting..." : "Start"}
          </Button>
        </div>
        {reason && (
          <p id="build-note" className="hint">
            {reason}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 sm:justify-center">
        <span className="text-[15px] text-muted">Try an example:</span>
        {EXAMPLES.map((example) => (
          <button
            key={example.label}
            type="button"
            onClick={() => {
              setMessage(example.text);
              setError("");
            }}
            className="min-h-9 rounded-lg border border-edge bg-white px-3 text-sm hover:bg-paper"
          >
            {example.label}
          </button>
        ))}
      </div>
      <p id="describe-privacy" className="hint sm:text-center">
        Use made-up details only: what you write is sent to an AI service.
      </p>
    </form>
  );
}
