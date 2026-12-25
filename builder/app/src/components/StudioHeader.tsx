"use client";

import { ArrowLeft, Download, ExternalLink, Pencil, Rocket } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { Project } from "@/lib/types";
import { Button, ErrorNote } from "./ui";

const ACTION = "inline-flex items-center gap-2 rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium";

export function StudioHeader({
  project,
  canPublish,
  onChange,
}: {
  project: Project;
  canPublish: boolean;
  onChange: (project: Project) => void;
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
    <header className="border-b border-line bg-white px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Link href="/" className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
          <ArrowLeft aria-hidden className="size-4" /> All sites
        </Link>

        <div className="mr-auto min-w-0">
          {draft === null ? (
            <h1 className="min-w-0">
              <button
                type="button"
                onClick={() => setDraft(project.name)}
                title="Click to rename"
                className="group flex max-w-full items-center gap-2 rounded-md px-1 text-lg font-semibold hover:bg-paper"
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
                className="field !w-64 !py-1.5 text-lg font-semibold"
              />
              <span id="rename-note" className="hint">
                Enter saves, Esc cancels
              </span>
            </div>
          )}
        </div>

        {project.published_url && (
          <a href={project.published_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-sm font-medium text-ember-dark underline underline-offset-4">
            <ExternalLink aria-hidden className="size-4" />
            <span className="max-w-56 truncate">{project.published_url.replace(/^https?:\/\//, "")}</span>
          </a>
        )}

        {project.built ? (
          <a href={api.zipUrl(project.id)} className={`${ACTION} hover:bg-paper`}>
            <Download aria-hidden className="size-4" /> Download zip
          </a>
        ) : (
          <button type="button" disabled aria-describedby="not-built-note" className={`${ACTION} cursor-not-allowed opacity-50`}>
            <Download aria-hidden className="size-4" /> Download zip
          </button>
        )}

        {canPublish && (
          <Button
            onClick={publish}
            busy={busy === "publish"}
            disabled={!project.built}
            aria-describedby={project.built ? undefined : "not-built-note"}
            className="!px-3 !py-2 text-sm"
          >
            {busy !== "publish" && <Rocket aria-hidden className="size-4" />}
            {busy === "publish" ? "Publishing..." : project.published_url ? "Publish again" : "Publish"}
          </Button>
        )}
      </div>

      {!project.built && (
        <p id="not-built-note" className="hint mt-1 text-right">
          {canPublish ? "Download and Publish" : "Download"} will turn on after the first successful build.
        </p>
      )}
      {error && (
        <div className="mt-2">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
    </header>
  );
}
