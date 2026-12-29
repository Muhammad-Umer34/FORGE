"use client";

import { LayoutTemplate, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { relativeTime, siteStatus, type Tone } from "@/lib/format";
import type { Project } from "@/lib/types";
import { ConfirmDialog, ErrorNote } from "./ui";

const BADGE: Record<Tone, string> = {
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
  busy: "bg-ember-soft text-ember-dark",
  neutral: "bg-paper text-muted",
};

/** The site itself, drawn at a fifth of its size. It is only a picture: nothing in it can be clicked or focused. */
function Thumbnail({ url }: { url: string }) {
  return (
    <div aria-hidden className="relative h-31 overflow-hidden border-b border-line bg-paper">
      {url ? (
        <iframe
          src={url}
          title=""
          tabIndex={-1}
          loading="lazy"
          sandbox="allow-scripts allow-same-origin"
          className="pointer-events-none absolute top-0 left-0 h-[500%] w-[500%] origin-top-left scale-20 bg-white"
        />
      ) : (
        <LayoutTemplate className="absolute inset-0 m-auto size-8 text-edge" strokeWidth={1.5} />
      )}
    </div>
  );
}

export function SiteList({ projects, onDeleted }: { projects: Project[]; onDeleted: (id: string) => void }) {
  const [toDelete, setToDelete] = useState<Project | null>(null);
  const [error, setError] = useState("");

  async function remove(project: Project) {
    setToDelete(null);
    setError("");
    try {
      await api.deleteProject(project.id);
      onDeleted(project.id);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <section aria-labelledby="sites-heading">
      <h2 id="sites-heading" className="text-xl font-bold tracking-tight">
        Your sites
      </h2>
      <div className="mt-4 flex flex-col gap-4">
        <ErrorNote>{error}</ErrorNote>
        {projects.length === 0 ? (
          <p className="rounded-xl border border-dashed border-edge px-5 py-8 text-center text-muted">
            You have not built a site yet. Describe one above and press Start. It will show up here.
          </p>
        ) : (
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,240px),1fr))] gap-4.5">
            {projects.map((project) => {
              const status = siteStatus(project);
              return (
                <li key={project.id} className="card flex flex-col overflow-hidden">
                  <Thumbnail url={project.preview_url} />
                  <div className="flex flex-1 flex-col gap-2 px-4 pt-3.5 pb-2.5">
                    <div className="flex items-start justify-between gap-2.5">
                      <h3 className="min-w-0 font-semibold [overflow-wrap:anywhere]">{project.name}</h3>
                      <span className={`shrink-0 rounded-md px-2 py-0.5 text-[13px] font-semibold ${BADGE[status.tone]}`}>
                        {status.label}
                      </span>
                    </div>
                    <p className="hint">Updated {relativeTime(project.updated_at)}</p>
                    <div className="mt-auto flex items-center justify-between">
                      <Link href={`/projects/${project.id}`} className="link inline-flex min-h-11 items-center">
                        Open site<span className="sr-only">: {project.name}</span>
                      </Link>
                      <button
                        type="button"
                        onClick={() => setToDelete(project)}
                        aria-label={`Delete ${project.name}`}
                        title="Delete this site"
                        className="-mr-3 grid size-11 place-items-center rounded-lg text-muted hover:bg-bad-soft hover:text-bad"
                      >
                        <Trash2 aria-hidden className="size-4" />
                      </button>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={toDelete !== null}
        title="Delete this site?"
        confirmLabel="Delete site"
        cancelLabel="Keep it"
        onConfirm={() => toDelete && remove(toDelete)}
        onCancel={() => setToDelete(null)}
      >
        &quot;{toDelete?.name}&quot; will be removed from the studio, together with its conversation. This cannot be
        undone. A copy you published and a project in your Supabase account stay online.
      </ConfirmDialog>
    </section>
  );
}
