"use client";

import { History } from "lucide-react";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { plural } from "@/lib/format";
import { deriveStages, isBusy, isLive } from "@/lib/runs";
import type { Activity, Project, Run, Stage, Tab } from "@/lib/types";
import { useRunStream } from "@/lib/useRunStream";
import { ActivityList } from "./ActivityList";
import { ChatButtons, ConnectSupabase } from "./ChatButtons";
import { PlanCard } from "./PlanCard";
import { QuestionCard } from "./QuestionCard";
import { ResultCard } from "./ResultCard";
import { StageProgress } from "./StageProgress";
import { StopBuild } from "./StopBuild";
import { Button, ConfirmDialog, ErrorNote } from "./ui";

const DOING: Record<Stage, string> = {
  understand: "Reading your request",
  plan: "Planning your site",
  build: "Building your site",
  test: "Testing your site",
  review: "Reviewing your site",
};

function workingTitle(run: Run, items: Activity[]): string {
  if (run.status === "queued") return run.queue_position > 0 ? "In the queue" : "Starting";
  if (run.kind === "restore") return "Bringing back the earlier version";
  if (run.kind === "question") return "Finding your answer";
  const stage = deriveStages(items, run).find((s) => s.state === "active")?.id ?? "understand";
  return run.kind === "edit" && stage === "build" ? "Making your change" : DOING[stage];
}

function workingText(run: Run): string {
  if (run.status === "queued" && run.queue_position > 0) return `${plural(run.queue_position, "build")} ahead of yours.`;
  if (run.kind === "restore") return "This takes a few seconds.";
  if (run.kind === "question") return "This usually takes less than a minute.";
  if (run.kind === "edit") return "This usually takes 1 to 4 minutes.";
  return `A ${run.mode === "single-agent" ? "quick build takes about 1 minute" : "full build takes about 5 to 15 minutes"}. You can leave this page and come back.`;
}

export function RunBlock({
  run,
  project,
  items,
  isLast,
  canGoBack,
  undoTo,
  askToConnect,
  wide = false,
  foldMessage = false,
  onRun,
  onActivity,
  onOpen,
  onRetry,
}: {
  run: Run;
  project: Project;
  items: Activity[];
  /** Only the newest request can be tried again, and only the newest answer has buttons. */
  isLast: boolean;
  /** The site can be put back to how this request left it: it is not the version shown now, and nothing is building. */
  canGoBack: boolean;
  /** This request made the version shown now, and this is the request that left the one before it. */
  undoTo?: Run;
  /** This is the newest finished build of a site that saves data, and it has no database yet. */
  askToConnect: boolean;
  /** The full-screen conversation, before the site exists. There the header holds "Stop this build". */
  wide?: boolean;
  /** The description the site was built from: long, and read once, so the panel opens with the result instead. */
  foldMessage?: boolean;
  onRun: (run: Run) => void;
  onActivity: (runId: string, item: Activity) => void;
  onOpen: (tab: Tab) => void;
  onRetry: (run: Run) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmBack, setConfirmBack] = useState(false);

  const live = isLive(run.status);
  const reconnecting = useRunStream(run.id, live, {
    lastSeq: () => items.at(-1)?.seq ?? 0,
    onActivity: (item) => onActivity(run.id, item),
    onRun,
  });

  async function act(action: () => Promise<Run | void>) {
    setBusy(true);
    setError("");
    try {
      const updated = await action();
      if (updated) onRun(updated);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const halted = run.status === "failed" || run.status === "cancelled";
  const tryAgain = isLast && (
    <Button variant="primary" busy={busy} onClick={() => act(() => onRetry(run))}>
      Try again
    </Button>
  );

  return (
    <article aria-label={`Request: ${run.message}`} className={`@container flex flex-col ${wide ? "gap-8" : "gap-4"}`}>
      {wide && run.status !== "answered" && <StageProgress items={items} run={run} />}

      {!foldMessage && (
        <p className="ml-10 max-w-[620px] self-end rounded-[14px] bg-ink px-4 py-2.5 whitespace-pre-wrap text-white [overflow-wrap:anywhere]">
          {run.kind === "restore" ? "Go back to an earlier version" : run.message}
        </p>
      )}

      {!wide && (isBusy(run.status) || halted) && run.kind !== "restore" && run.kind !== "question" && (
        <StageProgress items={items} run={run} />
      )}

      {live && (
        <section className="flex flex-col gap-4">
          <div aria-live="polite">
            <h2 className="text-lg font-bold tracking-tight @xl:text-[28px] @xl:leading-tight">{workingTitle(run, items)}</h2>
            <p className="mt-1 text-muted">{workingText(run)}</p>
          </div>
          {reconnecting && (
            <p role="status" className="rounded-lg bg-warn-soft px-3.5 py-2.5 text-warn">
              Lost the live connection. Trying again every few seconds. Your build keeps going in the meantime.
            </p>
          )}
          <ActivityList items={items} live />
          {wide && <p className="text-muted">When it is ready, your site opens here with a chat beside it for changes.</p>}
        </section>
      )}

      {run.status === "waiting" && run.waiting === "questions" && (
        <QuestionCard
          questions={run.questions}
          busy={busy}
          onSubmit={(answers) => act(() => api.sendAnswers(run.id, answers))}
        />
      )}

      {run.status === "waiting" && run.waiting === "plan" && run.plan && (
        <PlanCard
          plan={run.plan}
          changesLeft={run.plan_changes_left}
          busy={busy}
          onDecide={(approved, change) => act(() => api.decidePlan(run.id, approved, change))}
        />
      )}

      {run.status === "done" && <ResultCard run={run} />}
      {askToConnect && (
        <div className="flex flex-col items-start gap-2">
          <p>This site needs a database to save its data. Connect your Supabase account and FORGE sets one up there.</p>
          <ConnectSupabase project={project} />
        </div>
      )}

      {foldMessage && (
        <details>
          <summary className="w-fit text-[15px] font-semibold text-muted hover:text-ink">What you asked for</summary>
          <p className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">{run.message}</p>
        </details>
      )}

      {run.status === "done" && canGoBack && (
        <div>
          <Button busy={busy} onClick={() => setConfirmBack(true)}>
            <History aria-hidden className="size-4" /> Go back to this version
          </Button>
        </div>
      )}

      {run.status === "done" && undoTo && (
        <div>
          <Button busy={busy} onClick={() => act(() => api.restoreRun(undoTo.id))}>
            <History aria-hidden className="size-4" /> Undo this change
          </Button>
        </div>
      )}

      {halted && (
        <section className="flex flex-col gap-4">
          <div>
            <h2 className={`text-lg font-bold tracking-tight @xl:text-[28px] @xl:leading-tight ${run.status === "failed" ? "text-bad" : ""}`}>
              {run.status === "failed" ? "This build did not work" : "You stopped this build"}
            </h2>
            <p className="mt-1 whitespace-pre-wrap [overflow-wrap:anywhere]">
              {run.status === "failed"
                ? run.failure || "The team could not finish the site."
                : "Nothing more will happen on this request."}
            </p>
          </div>
          <ActivityList items={items} live={false} />
          {tryAgain && <div>{tryAgain}</div>}
        </section>
      )}

      {run.status === "answered" && (
        <p className="mr-6 self-start rounded-[14px] bg-paper px-4 py-2.5 whitespace-pre-wrap [overflow-wrap:anywhere]">
          <span className="sr-only">Answer: </span>
          {run.summary}
        </p>
      )}
      {isLast && <ChatButtons run={run} project={project} onOpen={onOpen} />}

      <ErrorNote>{error}</ErrorNote>
      {!wide && isBusy(run.status) && <StopBuild run={run} onRun={onRun} />}

      <ConfirmDialog
        open={confirmBack}
        title="Go back to this version?"
        confirmLabel="Go back"
        cancelLabel="Keep the site as it is"
        onConfirm={() => {
          setConfirmBack(false);
          act(() => api.restoreRun(run.id));
        }}
        onCancel={() => setConfirmBack(false)}
      >
        Your site will look and work as it did right after this request. Nothing is deleted: every later version stays
        in this conversation, and you can go to any of them in the same way.
      </ConfirmDialog>
    </article>
  );
}
