"use client";

import { Database } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { plural } from "@/lib/format";
import type { SiteDatabase } from "@/lib/types";
import { Button, ConfirmDialog, ErrorNote } from "./ui";

/**
 * Shown only for a site that saves data. Everyone sees who can reach the data, in plain words.
 * A team member also sees the changes waiting to go live, and is the one who approves them.
 */
export function DatabaseCard({ projectId }: { projectId: string }) {
  const [data, setData] = useState<SiteDatabase | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [justDone, setJustDone] = useState(false);

  useEffect(() => {
    let active = true;
    api
      .database(projectId)
      .then((result) => active && setData(result))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [projectId]);

  async function goLive() {
    setConfirm(false);
    setBusy(true);
    setError("");
    try {
      setData(await api.pushDatabase(projectId));
      setJustDone(true);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!data?.has_database) return <ErrorNote>{error}</ErrorNote>;
  const waiting = data.pending.length;

  return (
    <section aria-labelledby="database-title" className="card flex flex-col gap-3 p-4">
      <h2 id="database-title" className="flex items-center gap-2 font-semibold">
        <Database aria-hidden className="size-5 text-ember-deep" /> This site saves data
      </h2>

      {data.rules.length > 0 && (
        <div>
          <h3 className="text-sm font-medium">Who can see and change the data</h3>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
            {data.rules.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
          <p className="hint mt-1.5">Every rule was tried for real on a test copy of the database before the build finished.</p>
        </div>
      )}

      {data.problem && <p className="rounded-lg bg-warn-soft px-3 py-2 text-sm text-warn">{data.problem}</p>}

      {!data.problem && waiting > 0 && (
        <div className="flex flex-col items-start gap-2">
          <p className="text-sm">
            {plural(waiting, "database change")} {waiting === 1 ? "is" : "are"} tested and waiting for your approval.
            Until you approve, the site shows its pages but cannot save anything.
          </p>
          <Button variant="primary" busy={busy} disabled={!data.can_push} onClick={() => setConfirm(true)}>
            Put the database live
          </Button>
        </div>
      )}

      {!data.problem && waiting === 0 && data.applied.length > 0 && (
        <p className="rounded-lg bg-ok-soft px-3 py-2 text-sm text-ok">
          {justDone ? "Done. " : ""}The database is live and up to date.{" "}
          {data.connected
            ? "The site is connected to it: sign-up and saved data now work in the preview."
            : "The site is not connected to it yet: the server has no Supabase address and public key set."}
        </p>
      )}

      <ErrorNote>{error}</ErrorNote>

      <ConfirmDialog
        open={confirm}
        title="Put the database live?"
        confirmLabel="Put it live"
        cancelLabel="Not now"
        onConfirm={goLive}
        onCancel={() => setConfirm(false)}
      >
        This creates the site&apos;s tables and access rules in the team&apos;s Supabase project. They are tested once
        more first, and nothing is sent if a test fails. Nothing existing is deleted. It cannot be undone from here.
      </ConfirmDialog>
    </section>
  );
}
