// D:\FYP\FORGE-1\frontend\src\components\clarification\ForgeStudio.tsx
"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/services/client";
import { listRequests } from "@/services/projects";
import {
  cancelRequest, confirmBrief, createRequest, decidePlan, getRequest, readImageColours, resumeRequest, retryBuild, retryPlan,
  followRun, BuildEvent, previewStatus, progressOf, sendMessage, settleRun, startPreview,
} from "@/services/requests";
import { RequestSummary } from "@/types/auth";
import { ConfirmationDecision, PlanDecision, ReplyData, RequestEnvelope } from "@/types/request";
import { ConfirmationPanel } from "./ConfirmationPanel";
import { OutcomeView, StoppedView } from "./OutcomeView";
import { PlanReview } from "./PlanReview";
import { ChatThread } from "./ChatThread";
import { ComposerReply, RequestComposer } from "./RequestComposer";
import { RequestHistory } from "./RequestHistory";
import { StartOverDialog } from "./StartOverDialog";
import { BuildPanel } from "./BuildPanel";
import { Step, StudioHeader } from "./StudioHeader";
import { StageKind, StageProgress, StageStep } from "./StageProgress";

type Busy = StageKind;

// One project = one website (D-200): its current request is the latest one, unless that one ended
// without a website. The server's list decides, so any browser or device opens the same screen.
const ACTIVE: ReadonlyArray<RequestSummary["status"]> = [
  "processing", "needs_clarification", "awaiting_confirmation", "complete", "paused", "awaiting_plan_approval", "planned",
  "planning", "built",
];

// A plan approved for building ("planned") or a finished site ("built", D-400): both show the build step.
const isBuiltStatus = (status: string | undefined) => status === "planned" || status === "built";

function stepFor(envelope: RequestEnvelope | null): Step {
  if (!envelope) return "describe";
  if (envelope.status === "needs_clarification") return "answer";
  if (envelope.status === "awaiting_confirmation") return "confirm";
  if (isBuiltStatus(envelope.status)) return "build";
  return "plan";
}

interface ForgeStudioProps {
  projectId: string;
  projectName: string;
}

export default function ForgeStudio({ projectId, projectName }: ForgeStudioProps) {
  const [history, setHistory] = useState<RequestSummary[]>([]);
  const [envelope, setEnvelope] = useState<RequestEnvelope | null>(null);
  const [busy, setBusy] = useState<Busy | null>(null);
  const [opening, setOpening] = useState(true);       // the project's current request is still loading (R3)
  const [error, setError] = useState<string | null>(null);
  const [lastPrompt, setLastPrompt] = useState("");
  const [reply, setReply] = useState<ComposerReply | null>(null);
  const [composerKey, setComposerKey] = useState(0);
  const [confirmingStartOver, setConfirmingStartOver] = useState(false);
  const [buildEvents, setBuildEvents] = useState<BuildEvent[]>([]);
  const [streamed, setStreamed] = useState("");                    // the chat reply as far as it has been written (D-331)
  const [chatLines, setChatLines] = useState<string[]>([]);
  const [stage, setStage] = useState<StageStep | null>(null);   // the latest real progress step, if the backend sent one   // FORGE's "Checking / Saved" lines for the chat reply in progress
  const replayed = useRef<string | null>(null);
  const openedCurrent = useRef(false);

  const settle = (first: RequestEnvelope) => settleRun(projectId, first, setStage);

  // Whether the shown site's preview still runs (D-470); stable, so the panel checks on its own timer only.
  const previewRequest = envelope?.request_id;
  const checkPreview = useCallback(
    () => (previewRequest ? previewStatus(projectId, previewRequest) : Promise.reject(new Error("no request"))),
    [projectId, previewRequest],
  );

  const run = async (kind: Busy, call: () => Promise<RequestEnvelope>, said?: string) => {
    setBusy(kind);
    setStage(null);
    setError(null);
    try {
      const next = await settle(await call());
      if (next.status === "reply") {
        // Not a website request: answer on the start screen; no run to resume (D-150).
        setReply({ said: said ?? "", data: next.data as ReplyData });
        setEnvelope(null);
        setLastPrompt("");
        setComposerKey((k) => k + 1);
        return;
      }
      setReply(null);
      setEnvelope(next);
    } catch (err) {
      // 409 on an open request: the run moved on (another tab, a restart, a step still running), so this screen
      // is out of date. Show where the request really stands instead of an error under a stale screen.
      if (err instanceof ApiError && err.status === 409 && envelope) {
        try {
          setEnvelope(await getRequest(projectId, envelope.request_id));
          setError(err.message);                    // why the screen changed, e.g. answered in another tab
          return;
        } catch {
          /* fall through to the original message */
        }
      }
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(null);
    }
  };

  // The project's requests, shown under the composer; refreshed whenever it shows again. The first time,
  // the project's current request (newest first) is opened instead of an empty composer.
  useEffect(() => {
    if (envelope) return;
    let active = true;
    // the list is a convenience: if it fails, the composer simply shows without it
    listRequests(projectId).catch((): RequestSummary[] => []).then(async (list) => {
      if (!active) return;
      setHistory(list);
      if (openedCurrent.current) return;
      openedCurrent.current = true;
      const current = list[0];
      if (!current || !ACTIVE.includes(current.status)) {
        setOpening(false);
        return;
      }
      setBusy("restore");
      try {
        const env = await getRequest(projectId, current.id);
        // still working after a reload: follow it again (D-470)
        if (active) setEnvelope(await settleRun(projectId, env, setStage));
      } catch {
        /* deleted meanwhile, or not ours: the composer stays */
      } finally {
        if (active) {
          setBusy(null);
          setOpening(false);
        }
      }
    });
    return () => {
      active = false;
    };
  }, [envelope, projectId]);

  const openRequest = (requestId: string) =>
    run("restore", () => getRequest(projectId, requestId));

  // Each new screen (chat, confirmation, outcome) starts at the top of the page.
  const screenKey = envelope ? `${envelope.status}-${envelope.request_id}` : "composer";
  useEffect(() => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: still ? "auto" : "smooth" });
  }, [screenKey]);

  // Back to the composer. Only for a request that ended without a website; otherwise ask first.
  const startOver = () => {
    setEnvelope(null);
    setError(null);
    setLastPrompt(""); // a fresh start gets an empty box; the prompt is kept only for "Try again"
    setReply(null);
    setBuildEvents([]); // the old site's build progress and preview belong to the old request (examiner test R8)
    replayed.current = null;
  };

  const requestStartOver = () => {
    if (envelope && ACTIVE.includes(envelope.status as RequestSummary["status"])) setConfirmingStartOver(true);
    else startOver();
  };

  const confirmStartOver = async () => {
    if (envelope) await cancelRequest(projectId, envelope.request_id); // errors are shown in the dialog
    setConfirmingStartOver(false);
    startOver();
  };

  const start = (prompt: string) => {
    setLastPrompt(prompt);
    run("start", () => createRequest(projectId, prompt), prompt);
  };

  // The chat (D-316): the reply comes back on the same call; the live "Checking / Saved" lines are read from the
  // events stream meanwhile. A short wait first, so the stream is opened after the run has started.
  const chatTurn = async (call: () => Promise<RequestEnvelope>, id: string): Promise<boolean> => {
    let sent = false;
    await run("message", async () => {
      setChatLines([]);
      setStreamed("");
      new Promise<void>((resolve) => window.setTimeout(resolve, 400))
        .then(() => followRun(projectId, id, (event) => {
          if (event.message) setChatLines((lines) => [...lines, event.message as string]);
          if (typeof event.stream === "string") setStreamed(event.stream);
        }))
        .catch(() => undefined);                   // the lines are a convenience; the reply does not depend on them
      const next = await call();
      sent = true;
      return next;
    });
    return sent;
  };

  const send = async (text: string): Promise<boolean> =>
    envelope ? chatTurn(() => sendMessage(projectId, envelope.request_id, text), envelope.request_id) : false;

  const decide = (d: ConfirmationDecision) => {
    if (d.decision === "edit" && envelope && envelope.status === "awaiting_confirmation") {
      // a change on the summary is another chat message when the chat is on; the reply is the next message or summary
      chatTurn(() => confirmBrief(projectId, envelope.request_id, d), envelope.request_id);
      return;
    }
    const kind: Busy = d.decision === "confirm" ? "confirm" : d.decision === "theme_source" ? "theme" : "cancel";
    if (envelope) run(kind, () => confirmBrief(projectId, envelope.request_id, d));
  };

  // A built request opened later (or after a reload): replay its stored build events, so the preview comes back.
  useEffect(() => {
    // A finished site reports "built" (D-400); see _envelope in backend/routes/requests.py.
    if (!envelope || !isBuiltStatus(envelope.status) || busy || replayed.current === envelope.request_id) return;
    if ("changes_left" in envelope.data && envelope.data.build?.status === "failed") return;   // no preview of a site that was not finished (D-298)
    const id = envelope.request_id;
    replayed.current = id;
    const add = (event: BuildEvent) => setBuildEvents((events) => [...events, event]);
    // The build log and the preview live in the server's memory, so neither survives a restart. Ask the backend for
    // the live preview: it returns the running one or starts it again from the site's saved files (D-240). The first
    // line is set after the effect, not during it, so the screen renders once (react-hooks/set-state-in-effect).
    Promise.resolve()
      .then(() => {
        setBuildEvents([{ message: "Opening the live preview of your site" }]);
        return startPreview(projectId, id);
      })
      .then(({ url }) => add({ message: "Live preview is running", url }))
      .catch((e) => add({ message: e instanceof ApiError ? e.message : "The live preview could not start." }));
  }, [envelope, busy, projectId]);

  const decidePlanStep = (d: PlanDecision) => {
    if (!envelope) return;
    const id = envelope.request_id;
    if (d.decision !== "approve") {
      run("plan", () => decidePlan(projectId, id, d));
      return;
    }
    // Approving starts the build in the background (D-233): follow its progress, then show where it ended.
    run("approve", async () => {
      const started = await decidePlan(projectId, id, d);
      if (started.status !== "processing") return started;
      setBuildEvents([]);
      replayed.current = id;
      await followRun(projectId, id, (event) => {
        const step = progressOf(event);
        if (step) setStage(step);
        else setBuildEvents((events) => [...events, event]);
      });
      return getRequest(projectId, id);
    });
  };

  // A failed build is tried again from the saved plan (D-298); progress is followed like a first build.
  const retry = () => {
    if (!envelope) return;
    const id = envelope.request_id;
    run("approve", async () => {
      const started = await retryBuild(projectId, id);
      if (started.status !== "processing") return started;
      setBuildEvents([]);
      replayed.current = id;
      await followRun(projectId, id, (event) => {
        const step = progressOf(event);
        if (step) setStage(step);
        else setBuildEvents((events) => [...events, event]);
      });
      return getRequest(projectId, id);
    });
  };

  const builtEnvelope = envelope && isBuiltStatus(envelope.status) && "changes_left" in envelope.data ? envelope.data : null;
  const buildFailed = builtEnvelope?.build?.status === "failed";
  const siteBuilt = !!builtEnvelope && !buildFailed;

  const resume = () => {
    if (envelope) run("restore", () => resumeRequest(projectId, envelope.request_id));
  };

  const cancel = () => {
    if (envelope) run("cancel", () => cancelRequest(projectId, envelope.request_id));
  };

  const readImage = (kind: "logo" | "screenshot", file: File) => {
    if (!envelope) return Promise.reject(new Error("No request is open."));
    return readImageColours(projectId, envelope.request_id, kind, file);
  };

  return (
    <>
      <StudioHeader
        step={stepFor(envelope)}
        failed={buildFailed}
        projectName={projectName}
        onStartOver={envelope && envelope.status !== "processing" ? requestStartOver : undefined}
        busy={busy !== null}
        dataHref={siteBuilt ? `/projects/${projectId}/data` : undefined}        // nothing to fill in before a site is built
        detailsHref={siteBuilt ? `/projects/${projectId}/details` : undefined}
      />

      <main id="main" className="relative z-[1] mx-auto w-full max-w-3xl flex-1 px-5 pt-12 pb-16 sm:px-8 sm:pt-16">
        {((busy && busy !== "message") || opening) && <StageProgress key={busy ?? "restore"} kind={busy ?? "restore"} step={stage} />}
        {buildEvents.length > 0 && (
          <BuildPanel events={buildEvents} running={busy === "approve"} detailsHref={`/projects/${projectId}/details`}
                      projectId={projectId}
                      onWake={envelope ? async () => {
                        const { url } = await startPreview(projectId, envelope.request_id);
                        setBuildEvents((events) => [...events, { message: "Live preview is running", url: `${url}${url.includes("?") ? "&" : "?"}w=${Date.now()}` }]);
                      } : undefined}
                      onCheck={checkPreview} />
        )}

        <div aria-busy={busy !== null} className={busy && busy !== "message" ? "pointer-events-none opacity-50 transition-opacity duration-300" : "transition-opacity duration-300"}>
          {!envelope && !opening && (
            <>
              <RequestComposer
                key={composerKey}
                onSubmit={start}
                busy={busy !== null}
                error={error}
                initialText={lastPrompt}
                reply={reply}
              />
              {history.length > 0 && (
                <p className="mt-4 text-[14px] text-ink-muted">
                  Building a different website?{" "}
                  <Link href="/projects" className="font-medium text-ember-strong underline-offset-2 hover:underline">
                    Create a new project
                  </Link>
                  .
                </p>
              )}
              <RequestHistory requests={history} onOpen={openRequest} busy={busy !== null} />
            </>
          )}

          {envelope?.status === "needs_clarification" && envelope.data.type === "chat" && (
            <ChatThread key={envelope.request_id} chat={envelope.data} busy={busy !== null} error={error} streamed={streamed} lines={chatLines} onSend={send} />
          )}

          {envelope?.status === "awaiting_confirmation" && (
            <ConfirmationPanel
              key={`${envelope.request_id}-${envelope.data.edits_left}`}
              screen={envelope.data}
              busy={busy !== null}
              error={error}
              onDecide={decide}
              onReadImage={readImage}
            />
          )}

          {(envelope?.status === "awaiting_plan_approval" || isBuiltStatus(envelope?.status)) && envelope && "changes_left" in envelope.data && (
            <PlanReview
              key={`${envelope.request_id}-${envelope.status}-${envelope.data.changes_left}-${envelope.data.notice ?? ""}`}
              plan={envelope.data}
              approved={isBuiltStatus(envelope.status)}
              busy={busy !== null}
              error={error}
              onDecide={decidePlanStep}
              onStartOver={requestStartOver}
              onRetry={retry}
            />
          )}

          {(envelope?.status === "paused" || envelope?.status === "processing" || envelope?.status === "planning") && (
            <StoppedView
              run={envelope}
              onContinue={resume}
              onCancel={cancel}
              onCheckAgain={() => openRequest(envelope.request_id)}
            />
          )}

          {envelope &&
            (envelope.status === "complete" ||
              envelope.status === "out_of_scope" ||
              envelope.status === "failed" ||
              envelope.status === "cancelled") && (
              <OutcomeView
                outcome={envelope}
                onStartOver={requestStartOver}
                onRetry={
                  envelope.status === "failed" && envelope.data.can_retry_plan
                    ? () => run("confirm", () => retryPlan(projectId, envelope.request_id))   // plan again, chat kept (D-327)
                    : lastPrompt ? () => start(lastPrompt) : undefined
                }
              />
            )}
        </div>
      </main>

      {confirmingStartOver && (
        <StartOverDialog onKeep={() => setConfirmingStartOver(false)} onStartOver={confirmStartOver} />
      )}

      <footer className="relative z-[1] border-t border-line/70">
        <div className="mx-auto max-w-5xl px-5 py-5 text-[12px] text-ink-faint sm:px-8">
          FORGE builds small-to-medium websites. Payments, logins and online stores with checkout are not supported yet.
        </div>
      </footer>
    </>
  );
}
