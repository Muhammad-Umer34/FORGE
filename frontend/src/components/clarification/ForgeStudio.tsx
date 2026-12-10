// D:\FYP\FORGE-1\frontend\src\components\clarification\ForgeStudio.tsx
"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/services/client";
import { listRequests } from "@/services/projects";
import {
  answerQuestion, cancelRequest, confirmBrief, createRequest, decidePlan, getRequest, readImageColours, resumeRequest, retryBuild, retryPlan,
  followRun, BuildEvent, sendMessage, startPreview,
} from "@/services/requests";
import { RequestSummary } from "@/types/auth";
import { ConfirmationDecision, PlanDecision, ReplyData, RequestEnvelope, UserAnswer } from "@/types/request";
import { ConfirmationPanel } from "./ConfirmationPanel";
import { OutcomeView, StoppedView } from "./OutcomeView";
import { PlanReview } from "./PlanReview";
import { ChatThread } from "./ChatThread";
import { QuestionCard } from "./QuestionCard";
import { ComposerReply, RequestComposer } from "./RequestComposer";
import { RequestHistory } from "./RequestHistory";
import { StartOverDialog } from "./StartOverDialog";
import { BuildPanel } from "./BuildPanel";
import { Step, StudioHeader } from "./StudioHeader";

type Busy = "start" | "answer" | "message" | "confirm" | "restore" | "theme" | "plan" | "approve";

// Live runs took roughly 4-13 s per step; confirming now also plans the site (D-204), which takes longer.
const PROGRESS: Record<Busy, string[]> = {
  start: ["Reading your request", "Matching it to what FORGE can build", "Preparing your next step"],
  answer: ["Saving your answer", "Checking what is still missing"],
  message: ["FORGE is reading your message"],
  confirm: [
    "Locking in your choices", "Writing the checks for your finished site", "Finding the right parts for each feature",
    "Designing your pages", "Planning what your site stores", "Writing your text", "Checking the plan",
  ],
  plan: ["Updating your plan", "Checking the plan again", "Writing your text"],
  approve: ["Locking in your plan"],
  restore: ["Picking up where you left off"],
  theme: ["Building your theme", "Reading the website's colours and fonts", "Checking every colour is easy to read"],
};

// One project = one website (D-200): its current request is the latest one, unless that one ended
// without a website. The server's list decides, so any browser or device opens the same screen.
const ACTIVE: ReadonlyArray<RequestSummary["status"]> = [
  "processing", "needs_clarification", "awaiting_confirmation", "complete", "paused", "awaiting_plan_approval", "planned",
  "planning", "built",
];

// D-400: a finished site reports "built"; "planned" means approved and not finished yet. Both show the build step.
type ApprovedPlan = Extract<RequestEnvelope, { status: "awaiting_plan_approval" | "planned" | "built" }>;
const approvedPlan = (e: RequestEnvelope | null | undefined): e is ApprovedPlan =>
  e?.status === "planned" || e?.status === "built";

// Steps that plan or build can run for minutes: say so, and show the time, so a long wait never looks frozen (R5).
const EXPECTED: Partial<Record<Busy, string>> = {
  confirm: "Planning usually takes 1 to 2 minutes.",
  plan: "Replanning usually takes about a minute.",
  approve: "Building usually takes 1 to 3 minutes.",
};

function ProgressNote({ busy }: { busy: Busy }) {
  const [index, setIndex] = useState(0);
  const [seconds, setSeconds] = useState(0);
  const messages = PROGRESS[busy];

  useEffect(() => {
    const timer = window.setInterval(() => setIndex((i) => Math.min(i + 1, messages.length - 1)), 3500);
    const clock = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => {
      window.clearInterval(timer);
      window.clearInterval(clock);
    };
  }, [messages.length]);

  return (
    <div role="status" aria-live="polite" className="sticky top-3 z-30 mb-8 flex flex-wrap items-center gap-3 rounded-lg border border-line bg-paper/95 px-4 py-3 text-[14px] text-ink-muted shadow-sm backdrop-blur-sm">
      <span aria-hidden="true" className="flex gap-1">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-ember"
            style={{ animationDelay: `${i * 180}ms` }}
          />
        ))}
      </span>
      <span key={index} className="animate-rise">{messages[index]}…</span>
      {EXPECTED[busy] && seconds >= 10 && (
        <span className="text-ink-faint">
          {Math.floor(seconds / 60) > 0 ? `${Math.floor(seconds / 60)} min ` : ""}{seconds % 60} s. {EXPECTED[busy]}
        </span>
      )}
    </div>
  );
}

function stepFor(envelope: RequestEnvelope | null): Step {
  if (!envelope) return "describe";
  if (envelope.status === "needs_clarification") return "answer";
  if (envelope.status === "awaiting_confirmation") return "confirm";
  if (approvedPlan(envelope)) return "build";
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
  const [chatLines, setChatLines] = useState<string[]>([]);   // FORGE's "Checking / Saved" lines for the chat reply in progress
  const replayed = useRef<string | null>(null);
  const openedCurrent = useRef(false);

  const run = async (kind: Busy, call: () => Promise<RequestEnvelope>, said?: string) => {
    setBusy(kind);
    setError(null);
    try {
      const next = await call();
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
        if (active) setEnvelope(env);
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

  // Each new screen (question, confirmation, outcome) starts at the top of the page.
  const screenKey = envelope
    ? `${envelope.status}-${envelope.status === "needs_clarification" && envelope.data.type === "question" ? envelope.data.question_id : ""}`
    : "composer";
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "smooth" });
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

  const answer = (a: UserAnswer) => {
    if (envelope) run("answer", () => answerQuestion(projectId, envelope.request_id, a));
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
    const kind: Busy = d.decision === "confirm" ? "confirm" : d.decision === "theme_source" ? "theme" : "answer";
    if (envelope) run(kind, () => confirmBrief(projectId, envelope.request_id, d));
  };

  // A built request opened later (or after a reload): replay its stored build events, so the preview comes back.
  useEffect(() => {
    // A built request reports "built" (D-400; "planned" before it); see _envelope in backend/routes/requests.py.
    if (!envelope || !approvedPlan(envelope) || busy || replayed.current === envelope.request_id) return;
    if (envelope.data.build?.status === "failed") return;   // no preview of a site that was not finished (D-298)
    const id = envelope.request_id;
    replayed.current = id;
    setBuildEvents([]);
    const add = (event: BuildEvent) => setBuildEvents((events) => [...events, event]);
    // The build log and the preview live in the server's memory, so neither survives a restart. Ask the backend for
    // the live preview: it returns the running one or starts it again from the site's saved files (D-240).
    add({ message: "Opening the live preview of your site" });
    startPreview(projectId, id)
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
      await followRun(projectId, id, (event) => setBuildEvents((events) => [...events, event]));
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
      await followRun(projectId, id, (event) => setBuildEvents((events) => [...events, event]));
      return getRequest(projectId, id);
    });
  };

  const buildFailed = approvedPlan(envelope) && envelope.data.build?.status === "failed";
  const siteBuilt = approvedPlan(envelope) && !buildFailed;

  const resume = () => {
    if (envelope) run("restore", () => resumeRequest(projectId, envelope.request_id));
  };

  const cancel = () => {
    if (envelope) run("answer", () => cancelRequest(projectId, envelope.request_id));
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
        {((busy && busy !== "message") || opening) && <ProgressNote key={busy ?? "restore"} busy={busy ?? "restore"} />}
        {buildEvents.length > 0 && (
          <BuildPanel events={buildEvents} running={busy === "approve"} detailsHref={`/projects/${projectId}/details`}
                      projectId={projectId} />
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

          {envelope?.status === "needs_clarification" && envelope.data.type === "question" && (
            <QuestionCard key={envelope.data.question_id} question={envelope.data} busy={busy !== null} error={error} onAnswer={answer} />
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

          {(envelope?.status === "awaiting_plan_approval" || approvedPlan(envelope)) && (
            <PlanReview
              key={`${envelope.request_id}-${envelope.status}-${envelope.data.changes_left}-${envelope.data.notice ?? ""}`}
              plan={envelope.data}
              approved={approvedPlan(envelope)}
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
