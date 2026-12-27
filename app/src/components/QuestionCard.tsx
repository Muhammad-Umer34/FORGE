"use client";

import { useState } from "react";
import type { Question } from "@/lib/types";
import { Button } from "./ui";

const COUNT = ["No", "One", "Two", "Three", "Four", "Five"];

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
      className="flex flex-col"
    >
      <h2 className="text-xl font-bold tracking-tight @xl:text-[28px] @xl:leading-tight">
        {COUNT[questions.length] ?? questions.length} quick {questions.length === 1 ? "question" : "questions"}
      </h2>
      <p className="mt-1 mb-5 text-muted">Your answers help us plan the right site. Skip any you like.</p>

      {questions.map((question, index) => (
        <fieldset key={index} className="border-t border-line py-5.5">
          <legend className="float-left mb-3 w-full text-lg leading-snug font-semibold">{question.text}</legend>
          <div className="clear-both flex flex-wrap gap-2">
            {question.options.map((option) => {
              const chosen = drafts[index].choice === option && !drafts[index].typed.trim();
              return (
                <button
                  key={option}
                  type="button"
                  aria-pressed={chosen}
                  onClick={() => update(index, { choice: chosen ? "" : option, typed: "" })}
                  className={`min-h-11 rounded-lg border px-4 py-2 text-left transition-colors ${
                    chosen ? "border-ink bg-ink text-white" : "border-edge bg-white hover:bg-paper"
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
            placeholder="Or type your own answer"
            className="field mt-3 max-w-[460px]"
          />
        </fieldset>
      ))}

      <div className="flex flex-wrap items-center gap-3 border-t border-line pt-5.5">
        <Button type="submit" variant="primary" busy={busy} disabled={!answered} aria-describedby="answers-note">
          Send answers
        </Button>
        <Button disabled={busy} onClick={() => onSubmit(questions.map(() => ""))}>
          Skip the questions
        </Button>
        <p id="answers-note" className="text-[15px] text-muted">
          {answered ? "Questions you leave empty are skipped." : "Answer at least one question to send."}
        </p>
      </div>
    </form>
  );
}
