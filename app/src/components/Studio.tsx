"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "@/lib/api";
import { isBusy } from "@/lib/runs";
import type { Activity, NewRun, Project, Run, Tab, User } from "@/lib/types";
import { CodePane } from "./CodePane";
import { Conversation } from "./Conversation";
import { DetailsPane } from "./DetailsPane";
import { PreviewPane } from "./PreviewPane";
import { StudioHeader } from "./StudioHeader";
import { Button, ErrorNote, Loading, PageMessage } from "./ui";

const TABS: { value: Tab; label: string }[] = [
  { value: "preview", label: "Preview" },
  { value: "code", label: "Code" },
  { value: "details", label: "Details" },
];

export function Studio() {
  const { id } = useParams<{ id: string }>();
  const [user, setUser] = useState<User | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [activity, setActivity] = useState<Record<string, Activity[]>>({});
  const [loadError, setLoadError] = useState("");
  const [refreshError, setRefreshError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [tab, setTab] = useState<Tab>("preview");
  const [chatOpen, setChatOpen] = useState(true);
  // Requests whose end we have already reacted to, so the site is refreshed once per finished request.
  const settled = useRef(new Set<string>());
  const site = useRef<HTMLElement>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [me, data] = await Promise.all([api.me(), api.project(id)]);
        const histories = await Promise.all(data.runs.map((run) => api.activity(run.id)));
        if (!active) return;
        const loaded = histories.map((history) => history.run);
        settled.current = new Set(loaded.filter((run) => !isBusy(run.status)).map((run) => run.id));
        // Back from Supabase: open the tab with the Database card, which says how it went.
        if (new URLSearchParams(window.location.search).has("supabase")) setTab("details");
        setUser(me);
        setProject(data.project);
        setRuns(loaded);
        setActivity(Object.fromEntries(histories.map((history) => [history.run.id, history.items])));
      } catch (e) {
        if (active) setLoadError(errorText(e));
      }
    })();
    return () => {
      active = false;
    };
  }, [id, attempt]);

  const handleRun = useCallback(
    (run: Run) => {
      setRuns((old) => (old.some((r) => r.id === run.id) ? old.map((r) => (r.id === run.id ? run : r)) : [...old, run]));
      if (isBusy(run.status) || settled.current.has(run.id)) return;
      settled.current.add(run.id);
      // A request just finished: the preview address, name and "built" state may have changed.
      api
        .project(id)
        .then((data) => {
          setProject(data.project);
          setRefreshError("");
        })
        .catch(() => setRefreshError("The build finished, but the page could not refresh itself. Reload the page to see the result."));
    },
    [id],
  );

  const handleActivity = useCallback((runId: string, item: Activity) => {
    setActivity((old) => {
      const list = old[runId] ?? [];
      // A reconnect can repeat steps: keep only the ones that are new.
      if (list.length > 0 && item.seq <= list[list.length - 1].seq) return old;
      return { ...old, [runId]: [...list, item] };
    });
  }, []);

  const startRun = useCallback(
    async (request: NewRun) => {
      handleRun(await api.startRun(id, request));
    },
    [id, handleRun],
  );

  function openTab(next: Tab) {
    setTab(next);
    site.current?.scrollIntoView({ block: "start" });      // on a small screen the site is below the chat
  }

  if (!project || !user) {
    return (
      <PageMessage>
        {loadError ? (
          <>
            <ErrorNote>{loadError}</ErrorNote>
            <div className="flex gap-3">
              <Button
                onClick={() => {
                  setLoadError("");
                  setAttempt((n) => n + 1);
                }}
              >
                Try again
              </Button>
              <Link href="/" className="link inline-flex min-h-11 items-center px-2">
                Back to all sites
              </Link>
            </div>
          </>
        ) : (
          <Loading label="Opening your site..." />
        )}
      </PageMessage>
    );
  }

  const last = runs.at(-1);
  const lastDone = runs.findLast((run) => run.status === "done");
  const lastFinished = runs.findLast((run) => !isBusy(run.status));
  const version = lastDone?.id ?? "";

  // Until the site exists the whole screen is the conversation. After that, changes are asked for beside the site.
  const wide = !project.built;
  const conversation = (
    <Conversation
      project={project}
      runs={runs}
      activity={activity}
      wide={wide}
      onRun={handleRun}
      onActivity={handleActivity}
      onStart={startRun}
      onOpen={openTab}
    />
  );

  return (
    <div className={`flex flex-col ${wide ? "h-dvh" : "min-h-dvh bg-paper lg:h-dvh"}`}>
      <StudioHeader
        project={project}
        canPublish={user.can_publish}
        building={last && isBusy(last.status) ? last : undefined}
        onChange={setProject}
        onRun={handleRun}
      />
      {refreshError && (
        <div className="border-b border-line bg-white px-5 py-2">
          <ErrorNote
            action={
              <button type="button" onClick={() => window.location.reload()} className="font-semibold underline underline-offset-4">
                Reload
              </button>
            }
          >
            {refreshError}
          </ErrorNote>
        </div>
      )}

      {wide ? (
        <main className="flex min-h-0 flex-1 flex-col">{conversation}</main>
      ) : (
        <main className="flex min-h-0 flex-1 flex-col lg:flex-row">
          <section
            aria-labelledby="changes-heading"
            hidden={!chatOpen}
            className="flex min-h-0 flex-col border-line bg-white max-lg:border-b lg:w-[348px] lg:shrink-0 lg:border-r [&[hidden]]:hidden"
          >
            <div className="flex items-center justify-between border-b border-line py-2 pr-5 pl-5">
              <h2 id="changes-heading" className="font-bold">
                Changes
              </h2>
              <button type="button" onClick={() => setChatOpen(false)} className="plain-button">
                Hide chat
              </button>
            </div>
            {conversation}
          </section>

          <section ref={site} aria-label="Your site" className="flex min-h-0 min-w-0 flex-1 flex-col">
            <div className="flex items-center gap-5.5 border-b border-line bg-white px-5">
              <div role="group" aria-label="Site views" className="mr-auto flex gap-5.5">
                {TABS.map(({ value, label }) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={value === tab}
                    onClick={() => setTab(value)}
                    className={`-mb-px min-h-11 border-b-2 px-1 font-semibold ${
                      value === tab ? "border-ember text-ink" : "border-transparent text-muted hover:text-ink"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {!chatOpen && (
                <button type="button" onClick={() => setChatOpen(true)} className="plain-button">
                  Show chat
                </button>
              )}
            </div>
            {tab === "preview" && <PreviewPane project={project} version={version} />}
            {tab === "code" && <CodePane key={version} projectId={project.id} />}
            {tab === "details" && <DetailsPane key={lastFinished?.id} run={lastFinished} onRun={handleRun} />}
          </section>
        </main>
      )}
    </div>
  );
}
