"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { errorText } from "@/lib/api";
import { isBusy, toBuildMode } from "@/lib/runs";
import type { Activity, NewRun, Project, Run, Tab } from "@/lib/types";
import { RunBlock } from "./RunBlock";
import { Button, ErrorNote } from "./ui";

const NEAR_BOTTOM_PX = 120;

/** `wide`: the whole screen, for the one request that builds the site. Otherwise the panel beside the finished site. */
export function Conversation({
  project,
  runs,
  activity,
  wide,
  onRun,
  onActivity,
  onStart,
  onOpen,
}: {
  project: Project;
  runs: Run[];
  activity: Record<string, Activity[]>;
  wide: boolean;
  onRun: (run: Run) => void;
  onActivity: (runId: string, item: Activity) => void;
  onStart: (request: NewRun) => Promise<void>;
  onOpen: (tab: Tab) => void;
}) {
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  const last = runs.at(-1);
  const inProgress = last !== undefined && isBusy(last.status);
  // New requests are built the same way as the latest one.
  const mode = last ? toBuildMode(last.mode) : "full";
  // The version on screen now is the newest one: every finished build that left a different one can be gone back to.
  const newest = runs.findLast((run) => run.status === "done" && run.version);
  const current = newest?.version;
  const before =
    newest?.kind === "edit" && !inProgress
      ? runs.slice(0, runs.indexOf(newest)).findLast((run) => run.status === "done" && run.version)
      : undefined;
  // The site begins with the first build that worked: attempts before it are not part of its history.
  const first = Math.max(0, runs.findIndex((run) => run.status === "done"));
  const shownRuns = wide ? runs.slice(-1) : runs.slice(first);

  // In the panel, keep the newest step in view, unless the owner scrolled up to read something.
  // Full screen, every new stage (questions, plan, building) starts at its top.
  const steps = runs.reduce((sum, run) => sum + (activity[run.id]?.length ?? 0), 0);
  const shown = useRef(runs.length);
  useEffect(() => {
    const box = scroller.current;
    // A new request is always the owner's own action (a message, or "Go back" pressed further up): show it.
    if (runs.length > shown.current) follow.current = true;
    shown.current = runs.length;
    if (!wide && box && follow.current) box.scrollTop = box.scrollHeight;
  }, [wide, steps, runs.length, last?.status]);
  useEffect(() => {
    if (wide) scroller.current?.scrollTo({ top: 0 });
  }, [wide, last?.waiting]);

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

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* "relative" keeps the hidden screen-reader labels inside this scrolling list; without it they stretch the page */}
      <div
        ref={scroller}
        onScroll={(e) => {
          const box = e.currentTarget;
          follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_BOTTOM_PX;
        }}
        className={`relative min-h-0 flex-1 overflow-y-auto p-5 ${wide ? "pt-8 pb-14" : "max-lg:max-h-[60dvh]"}`}
      >
        <div className={`mx-auto flex flex-col ${wide ? "max-w-[820px]" : "gap-7"}`}>
          {shownRuns.map((run) => (
            <RunBlock
              key={run.id}
              run={run}
              project={project}
              items={activity[run.id] ?? []}
              isLast={run === last}
              canGoBack={!inProgress && run.version !== "" && run.version !== current}
              undoTo={run === newest && before?.version !== current ? before : undefined}
              askToConnect={run === newest && project.connect === "first"}
              wide={wide}
              foldMessage={!wide && run === shownRuns[0] && run.status === "done"}
              onRun={onRun}
              onActivity={onActivity}
              onOpen={onOpen}
              onRetry={(failed) =>
                onStart({
                  message: failed.message,
                  mode: toBuildMode(failed.mode),
                  questions: true,
                  retry: true,
                })
              }
            />
          ))}
        </div>
      </div>

      {/* Full screen there is nothing to change yet, except after a question that was only answered. */}
      {(!wide || last?.status === "answered") && (
        <form onSubmit={send} className="border-t border-line bg-white px-5 py-4">
          <div className={wide ? "mx-auto max-w-[820px]" : ""}>
            <label htmlFor="composer" className="mb-1.5 block font-semibold">
              {wide ? "Describe the site you want" : "Ask for a change, or ask a question"}
            </label>
            <textarea
              id="composer"
              rows={2}
              maxLength={4000}
              value={message}
              disabled={inProgress}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit();
              }}
              placeholder={wide ? "" : "Make the header darker"}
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
                {inProgress
                  ? "You can write again when this build finishes."
                  : wide
                    ? "A full build takes about 5 to 15 minutes."
                    : "A change takes about 1 to 4 minutes."}
              </p>
              {!inProgress && (
                <Button type="submit" variant="primary" busy={sending} disabled={!message.trim()}>
                  Send
                </Button>
              )}
            </div>
          </div>
        </form>
      )}
    </div>
  );
}
