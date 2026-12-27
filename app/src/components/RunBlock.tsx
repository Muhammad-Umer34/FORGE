"use client";

import { History } from "lucide-react";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { plural } from "@/lib/format";
import { isLive } from "@/lib/runs";
import type { Activity, Run } from "@/lib/types";
import { useRunStream } from "@/lib/useRunStream";
import { ActivityList } from "./ActivityList";
import { PlanCard } from "./PlanCard";
import { QuestionCard } from "./QuestionCard";
import { ResultCard } from "./ResultCard";
import { StageProgress } from "./StageProgress";
import { Button, ConfirmDialog, ErrorNote, Spinner } from "./ui";

function workingText(run: Run): string {
  if (run.kind === "restore") return "Bringing back the earlier version. This takes a few seconds.";
  if (run.kind === "question") return "Finding your answer. This usually takes less than a minute.";
  if (run.kind === "edit") return "Making your change. This usually takes about a minute.";
  return run.mode === "single-agent"
    ? "Building your site. A quick build takes about 1 minute."
    : "The team is working on your site. A full build takes about 2 to 4 minutes.";
}

export function RunBlock({
  run,
  items,
  isLast,
  canGoBack,
  onRun,
  onActivity,
  onRetry,
}: {
  /** The site can be put back to how this request left it: it is not the version shown now, and nothing is building. */
  canGoBack: boolean;
  run: Run;
  items: Activity[];
  /** Only the newest request can be tried again. */
  isLast: boolean;
  onRun: (run: Run) => void;
  onActivity: (runId: string, item: Activity) => void;
  onRetry: (run: Run) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmStop, setConfirmStop] = useState(false);
  const [confirmBack, setConfirmBack] = useState(false);

  const reconnecting = useRunStream(run.id, isLive(run.status), {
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

  const tryAgain = isLast && (
    <Button variant="primary" busy={busy} onClick={() => act(() => onRetry(run))}>
      Try again
    </Button>
  );

  return (
    <article aria-label={`Request: ${run.message}`} className="flex flex-col gap-3">
      <p className="ml-8 self-end rounded-2xl rounded-br-md bg-ink px-4 py-2.5 whitespace-pre-wrap text-white">
        {run.message}
      </p>

      <div className="card flex flex-col gap-4 p-4 empty:hidden">
        {run.status !== "answered" && run.kind !== "restore" && <StageProgress items={items} run={run} />}
        <ActivityList items={items} />

        <div aria-live="polite" className="flex flex-col gap-3 empty:hidden">
          {reconnecting && (
            <p className="rounded-lg bg-warn-soft px-3 py-2 text-sm text-warn">
              Lost the live connection. Trying again every few seconds. Your build keeps going in the meantime.
            </p>
          )}

          {run.status === "queued" && (
            <p className="flex items-center gap-2 text-muted">
              <Spinner />
              {run.queue_position > 0
                ? `In the queue. ${plural(run.queue_position, "build")} ahead of yours.`
                : "Starting..."}
            </p>
          )}

          {run.status === "running" && (
            <p className="flex items-center gap-2 text-muted">
              <Spinner className="text-ember-deep" /> {workingText(run)}
            </p>
          )}
        </div>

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
            onStop={() => setConfirmStop(true)}
          />
        )}

        {run.status === "done" && <ResultCard run={run} />}

        {run.status === "done" && canGoBack && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Button busy={busy} onClick={() => setConfirmBack(true)} className="!px-3 !py-1.5 text-sm">
              <History aria-hidden className="size-4" /> Go back to this version
            </Button>
            <span className="hint">Undoes everything asked after this request. Free, and takes a few seconds.</span>
          </div>
        )}

        {run.status === "failed" && (
          <div className="flex flex-col items-start gap-3 rounded-xl border border-bad bg-bad-soft p-4">
            <div>
              <h3 className="font-semibold text-bad">This build did not work</h3>
              <p className="mt-1 whitespace-pre-wrap">{run.failure || "The team could not finish the site."}</p>
            </div>
            {tryAgain}
          </div>
        )}

        {run.status === "cancelled" && (
          <div className="flex flex-col items-start gap-3 rounded-xl bg-paper p-4 text-muted">
            <p className="whitespace-pre-wrap">{run.summary || "This build was stopped."}</p>
            {tryAgain}
          </div>
        )}

        <ErrorNote>{error}</ErrorNote>

        {(isLive(run.status) || (run.status === "waiting" && run.waiting === "questions")) && (
          <Button disabled={busy} onClick={() => setConfirmStop(true)} className="self-start !px-3 !py-1.5 text-sm">
            {run.status === "waiting" ? "Stop this build" : "Stop build"}
          </Button>
        )}
      </div>

      {run.status === "answered" && (
        <p className="mr-8 self-start rounded-2xl rounded-bl-md border border-line bg-white px-4 py-2.5 whitespace-pre-wrap">
          <span className="sr-only">Answer: </span>
          {run.summary}
        </p>
      )}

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

      <ConfirmDialog
        open={confirmStop}
        title="Stop this build?"
        confirmLabel="Stop build"
        cancelLabel="Keep building"
        onConfirm={() => {
          setConfirmStop(false);
          act(() => api.cancelRun(run.id));
        }}
        onCancel={() => setConfirmStop(false)}
      >
        The team will stop working on this request. Anything built by earlier requests stays as it is.
      </ConfirmDialog>
    </article>
  );
}
