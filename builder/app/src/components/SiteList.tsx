"use client";

import { Trash2 } from "lucide-react";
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
      <h2 id="sites-heading" className="text-xl font-semibold">
        Your sites
      </h2>
      <div className="mt-4 flex flex-col gap-4">
        <ErrorNote>{error}</ErrorNote>
        {projects.length === 0 ? (
          <p className="rounded-xl border border-dashed border-line px-5 py-8 text-center text-muted">
            You have not built a site yet. Describe one above and press &quot;Build my site&quot;. It will show up here.
          </p>
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2">
            {projects.map((project) => {
              const status = siteStatus(project);
              return (
                <li key={project.id} className="card flex flex-col gap-3 p-5">
                  <div className="flex items-start justify-between gap-3">
                    <h3 className="font-semibold break-words">{project.name}</h3>
                    <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-sm font-medium ${BADGE[status.tone]}`}>
                      {status.label}
                    </span>
                  </div>
                  <p className="hint">Updated {relativeTime(project.updated_at)}</p>
                  <div className="mt-auto flex items-center justify-between">
                    <Link
                      href={`/projects/${project.id}`}
                      className="rounded-lg border border-line bg-white px-4 py-2 font-medium hover:bg-paper"
                    >
                      Open<span className="sr-only"> {project.name}</span>
                    </Link>
                    <button
                      type="button"
                      onClick={() => setToDelete(project)}
                      aria-label={`Delete ${project.name}`}
                      title="Delete this site"
                      className="rounded-lg p-2 text-muted hover:bg-bad-soft hover:text-bad"
                    >
                      <Trash2 aria-hidden className="size-4" />
                    </button>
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
        undone.
      </ConfirmDialog>
    </section>
  );
}
