"use client";

import { ChevronLeft, Download, ExternalLink, Pencil, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { Project, Run } from "@/lib/types";
import { StopBuild } from "./StopBuild";
import { Button, ErrorNote, LINK_BUTTON } from "./ui";

export function StudioHeader({
  project,
  canPublish,
  building,
  onChange,
  onRun,
}: {
  project: Project;
  canPublish: boolean;
  /** The request that is being worked on, if there is one. */
  building: Run | undefined;
  onChange: (project: Project) => void;
  onRun: (run: Run) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "rename" | "publish">("");
  const [error, setError] = useState("");

  async function rename() {
    const name = (draft ?? "").trim();
    if (!name || name === project.name) return setDraft(null);
    setBusy("rename");
    setError("");
    try {
      await api.renameProject(project.id, name);
      onChange({ ...project, name });
      setDraft(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy("");
    }
  }

  async function publish() {
    setBusy("publish");
    setError("");
    try {
      const { published_url } = await api.publish(project.id);
      onChange({ ...project, published_url });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy("");
    }
  }

  return (
    <header className="border-b border-line bg-white px-5 py-2.5">
      <div className="flex flex-wrap items-center gap-x-4.5 gap-y-2">
        <Link href="/" className="plain-button max-sm:mr-auto">
          <ChevronLeft aria-hidden className="size-4" /> All sites
        </Link>

        <div className="min-w-0 max-sm:order-last max-sm:basis-full sm:mr-auto">
          {draft === null ? (
            <h1 className="min-w-0">
              <button
                type="button"
                onClick={() => setDraft(project.name)}
                title="Click to rename"
                className="group flex max-w-full items-center gap-2 rounded-md px-1 min-h-11 text-lg font-bold tracking-tight hover:bg-paper"
              >
                <span className="truncate">{project.name}</span>
                <Pencil aria-hidden className="size-3.5 shrink-0 text-muted" />
                <span className="sr-only">Rename this site</span>
              </button>
            </h1>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <input
                autoFocus
                value={draft}
                disabled={busy === "rename"}
                aria-label="Site name"
                aria-describedby="rename-note"
                maxLength={80}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => busy || setDraft(null)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") rename();
                  if (e.key === "Escape") setDraft(null);
                }}
                className="field !w-64 max-w-full text-lg font-semibold"
              />
              <span id="rename-note" className="hint">
                Enter saves, Esc cancels
              </span>
            </div>
          )}
        </div>

        {project.published_url && (
          <a href={project.published_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 link text-[15px]">
            <ExternalLink aria-hidden className="size-4" />
            <span className="max-w-56 truncate">{project.published_url.replace(/^https?:\/\//, "")}</span>
          </a>
        )}

        {project.built ? (
          <>
            <a href={api.zipUrl(project.id)} className={LINK_BUTTON}>
              <Download aria-hidden className="size-4" /> Download zip
            </a>
            {canPublish && (
              <Button variant="primary" onClick={publish} busy={busy === "publish"}>
                {busy !== "publish" && <Upload aria-hidden className="size-4" />}
                {busy === "publish" ? "Publishing..." : project.published_url ? "Publish again" : "Publish"}
              </Button>
            )}
          </>
        ) : (
          building && <StopBuild run={building} onRun={onRun} />
        )}
      </div>

      {error && (
        <div className="mt-2">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
    </header>
  );
}
