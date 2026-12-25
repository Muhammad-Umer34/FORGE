"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "@/lib/api";
import { isBusy } from "@/lib/runs";
import type { Activity, NewRun, Project, Run, User } from "@/lib/types";
import { CodePane } from "./CodePane";
import { Conversation } from "./Conversation";
import { DetailsPane } from "./DetailsPane";
import { PreviewPane } from "./PreviewPane";
import { StudioHeader } from "./StudioHeader";
import { Button, ErrorNote, Loading, PageMessage, Segmented } from "./ui";

type Tab = "preview" | "code" | "details";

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
  const [narrowView, setNarrowView] = useState<"chat" | "site">("chat");
  // Requests whose end we have already reacted to, so the site is refreshed once per finished request.
  const settled = useRef(new Set<string>());

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [me, data] = await Promise.all([api.me(), api.project(id)]);
        const histories = await Promise.all(data.runs.map((run) => api.activity(run.id)));
        if (!active) return;
        const loaded = histories.map((history) => history.run);
        settled.current = new Set(loaded.filter((run) => !isBusy(run.status)).map((run) => run.id));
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
              <Link href="/" className="rounded-lg px-4 py-2.5 font-medium underline underline-offset-4">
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

  return (
    <div className="flex h-dvh flex-col">
      <StudioHeader project={project} canPublish={user.can_publish} onChange={setProject} />
      {refreshError && (
        <div className="border-b border-line bg-white px-4 py-2">
          <ErrorNote
            action={
              <button type="button" onClick={() => window.location.reload()} className="font-medium underline underline-offset-4">
                Reload
              </button>
            }
          >
            {refreshError}
          </ErrorNote>
        </div>
      )}

      <div className="border-b border-line bg-white p-2 lg:hidden">
        <Segmented
          label="What to show"
          options={[
            { value: "chat", label: "Conversation" },
            { value: "site", label: "Preview" },
          ]}
          value={narrowView}
          onChange={setNarrowView}
          className="w-full"
        />
      </div>

      <div className="flex min-h-0 flex-1">
        <section
          aria-label="Conversation"
          className={`${narrowView === "chat" ? "flex" : "hidden"} min-h-0 w-full flex-col border-line lg:flex lg:w-[420px] lg:shrink-0 lg:border-r`}
        >
          <Conversation
            runs={runs}
            activity={activity}
            built={project.built}
            onRun={handleRun}
            onActivity={handleActivity}
            onStart={startRun}
          />
        </section>

        <section
          aria-label="Your site"
          className={`${narrowView === "site" ? "flex" : "hidden"} min-h-0 min-w-0 flex-1 flex-col lg:flex`}
        >
          <div className="border-b border-line bg-white px-4 py-2">
            <Segmented label="Site views" options={TABS} value={tab} onChange={setTab} />
          </div>
          {tab === "preview" && (
            <PreviewPane
              previewUrl={project.preview_url}
              version={version}
              building={last !== undefined && isBusy(last.status)}
            />
          )}
          {tab === "code" && <CodePane key={version} projectId={project.id} built={project.built} />}
          {tab === "details" && <DetailsPane key={lastFinished?.id} run={lastFinished} />}
        </section>
      </div>
    </div>
  );
}
