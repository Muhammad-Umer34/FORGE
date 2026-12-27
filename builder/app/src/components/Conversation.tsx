"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { errorText } from "@/lib/api";
import { isBusy, toBuildMode } from "@/lib/runs";
import type { Activity, NewRun, Run } from "@/lib/types";
import { RunBlock } from "./RunBlock";
import { Button, ErrorNote } from "./ui";

const NEAR_BOTTOM_PX = 120;

export function Conversation({
  runs,
  activity,
  built,
  onRun,
  onActivity,
  onStart,
}: {
  runs: Run[];
  activity: Record<string, Activity[]>;
  /** The site has been built successfully at least once. */
  built: boolean;
  onRun: (run: Run) => void;
  onActivity: (runId: string, item: Activity) => void;
  onStart: (request: NewRun) => Promise<void>;
}) {
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  const last = runs.at(-1);
  const inProgress = last !== undefined && isBusy(last.status);
  // Before the first successful build there is nothing to change yet: "Try again" is the one action.
  const retryOnly = !built && (last?.status === "failed" || last?.status === "cancelled");
  // New requests are built the same way as the latest one.
  const mode = last ? toBuildMode(last.mode) : "full";
  // The version on screen now is the newest one: every finished build that left a different one can be gone back to.
  const current = runs.findLast((run) => run.status === "done" && run.version)?.version;

  // Keep the newest step in view, unless the owner scrolled up to read something.
  const steps = runs.reduce((sum, run) => sum + (activity[run.id]?.length ?? 0), 0);
  const shown = useRef(runs.length);
  useEffect(() => {
    const box = scroller.current;
    // A new request is always the owner's own action (a message, or "Go back" pressed further up): show it.
    if (runs.length > shown.current) follow.current = true;
    shown.current = runs.length;
    if (box && follow.current) box.scrollTop = box.scrollHeight;
  }, [steps, runs.length, last?.status]);

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!message.trim() || inProgress) return;
    setSending(true);
    setError("");
    try {
      await onStart({ message: message.trim(), mode, questions: false });
      setMessage("");
      follow.current = true;
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSending(false);
    }
  }

  const note = inProgress
    ? "You can send a new request when this build finishes."
    : !message.trim()
      ? "Write a request to turn the Send button on."
      : "A change usually takes about a minute. A question is answered in a few seconds.";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* "relative" keeps the hidden screen-reader labels inside this scrolling list; without it they stretch the page */}
      <div
        ref={scroller}
        onScroll={(e) => {
          const box = e.currentTarget;
          follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_BOTTOM_PX;
        }}
        className="relative flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto p-4"
      >
        {runs.map((run, index) => (
          <RunBlock
            key={run.id}
            run={run}
            items={activity[run.id] ?? []}
            isLast={index === runs.length - 1}
            canGoBack={!inProgress && run.version !== "" && run.version !== current}
            onRun={onRun}
            onActivity={onActivity}
            onRetry={(failed) =>
              onStart({
                message: failed.message,
                mode: toBuildMode(failed.mode),
                questions: failed.questions.length > 0,
              })
            }
          />
        ))}
      </div>

      {!retryOnly && (
        <form onSubmit={send} className="border-t border-line bg-white p-4">
          <label htmlFor="composer" className="mb-1.5 block text-sm font-medium">
            Ask for a change, or ask a question about your site
          </label>
          <textarea
            id="composer"
            rows={2}
            value={message}
            disabled={inProgress}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit();
            }}
            placeholder={'For example: "Make the header darker" or "Which pages does my site have?"'}
            aria-describedby="composer-note"
            className="field resize-none"
          />
          {error && (
            <div className="mt-2">
              <ErrorNote>{error}</ErrorNote>
            </div>
          )}
          <div className="mt-2 flex items-center justify-between gap-3">
            <p id="composer-note" className="hint">
              {note}
            </p>
            <Button type="submit" variant="primary" busy={sending} disabled={inProgress || !message.trim()}>
              Send
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
