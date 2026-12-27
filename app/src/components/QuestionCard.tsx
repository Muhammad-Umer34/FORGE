"use client";

import { useState } from "react";
import type { Question } from "@/lib/types";
import { Button } from "./ui";

type Draft = { choice: string; typed: string };

export function QuestionCard({
  questions,
  busy,
  onSubmit,
}: {
  questions: Question[];
  busy: boolean;
  /** One answer per question, in the same order. "" means skipped. */
  onSubmit: (answers: string[]) => void;
}) {
  const [drafts, setDrafts] = useState<Draft[]>(() => questions.map(() => ({ choice: "", typed: "" })));
  const answers = drafts.map((draft) => draft.typed.trim() || draft.choice);
  const answered = answers.some(Boolean);

  const update = (index: number, draft: Draft) => setDrafts(drafts.map((old, i) => (i === index ? draft : old)));

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (answered) onSubmit(answers);
      }}
      className="rounded-xl border border-warn/40 bg-warn-soft/60 p-4"
    >
      <h3 className="font-semibold">A few quick questions</h3>
      <p className="hint">Your answers help the team plan the right site. Answer as many as you like.</p>

      <ol className="mt-4 flex flex-col gap-5">
        {questions.map((question, index) => (
          <li key={index}>
            <fieldset>
              <legend className="font-medium">
                {index + 1}. {question.text}
              </legend>
              <div className="mt-2 flex flex-wrap gap-2">
                {question.options.map((option) => {
                  const chosen = drafts[index].choice === option && !drafts[index].typed.trim();
                  return (
                    <button
                      key={option}
                      type="button"
                      aria-pressed={chosen}
                      onClick={() => update(index, { choice: chosen ? "" : option, typed: "" })}
                      className={`rounded-full border px-3 py-1.5 text-left text-sm ${
                        chosen ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ember"
                      }`}
                    >
                      {option}
                    </button>
                  );
                })}
              </div>
              <input
                type="text"
                value={drafts[index].typed}
                onChange={(e) => update(index, { choice: "", typed: e.target.value })}
                aria-label={`Your own answer to question ${index + 1}`}
                placeholder="or type your own answer"
                className="field mt-2 !py-2 text-sm"
              />
            </fieldset>
          </li>
        ))}
      </ol>

      <div className="mt-5 flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" busy={busy} disabled={!answered} aria-describedby="answers-note">
          Send answers
        </Button>
        <Button disabled={busy} onClick={() => onSubmit(questions.map(() => ""))}>
          Skip the questions
        </Button>
      </div>
      <p id="answers-note" className="hint mt-2">
        {answered
          ? "Questions you leave empty are skipped."
          : "Answer at least one question to send, or skip them and the team will decide for you."}
      </p>
    </form>
  );
}
