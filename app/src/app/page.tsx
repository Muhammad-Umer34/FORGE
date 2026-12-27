"use client";

import { TriangleAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { BuildForm } from "@/components/BuildForm";
import { SiteList } from "@/components/SiteList";
import { TopBar } from "@/components/TopBar";
import { Button, ErrorNote, Loading, PageMessage } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import type { Health, Project, User } from "@/lib/types";

type HomeData = { user: User; health: Health; projects: Project[] };

export default function HomePage() {
  const router = useRouter();
  const [data, setData] = useState<HomeData | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.all([api.me(), api.health(), api.projects()])
      .then(([user, health, projects]) => active && setData({ user, health, projects }))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [attempt]);

  if (!data) {
    return (
      <PageMessage>
        {error ? (
          <>
            <ErrorNote>{error}</ErrorNote>
            <Button
              onClick={() => {
                setError("");
                setAttempt((n) => n + 1);
              }}
            >
              Try again
            </Button>
          </>
        ) : (
          <Loading label="Opening the studio..." />
        )}
      </PageMessage>
    );
  }

  const problems = [data.health.model_problem, data.health.template_problem].filter(Boolean);

  return (
    <>
      <TopBar user={data.user} />
      <main className="mx-auto flex w-full max-w-3xl flex-col gap-12 px-4 py-10">
        {problems.length > 0 && (
          <div role="alert" className="flex gap-3 rounded-xl border border-warn/40 bg-warn-soft p-4 text-warn">
            <TriangleAlert aria-hidden className="mt-0.5 size-5 shrink-0" />
            <div>
              <p className="font-semibold">Builds cannot start yet</p>
              {problems.map((problem) => (
                <p key={problem}>{problem}</p>
              ))}
            </div>
          </div>
        )}

        <section aria-labelledby="build-heading" className="flex flex-col gap-5">
          <div>
            <h1 id="build-heading" className="text-3xl font-semibold tracking-tight">
              What would you like to build?
            </h1>
            <p className="mt-2 text-muted">
              Describe it in plain words. You will see the site take shape and can ask for changes afterwards.
            </p>
          </div>
          <BuildForm
            buildsLeft={data.user.builds_left_today}
            blocked={problems.length > 0}
            onCreated={(id) => router.push(`/projects/${id}`)}
          />
        </section>

        <SiteList
          projects={data.projects}
          onDeleted={(id) => setData({ ...data, projects: data.projects.filter((p) => p.id !== id) })}
        />
      </main>
    </>
  );
}
