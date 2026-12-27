"use client";

import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { Run } from "@/lib/types";
import { ConfirmDialog, ErrorNote } from "./ui";

export function StopBuild({ run, onRun }: { run: Run; onRun: (run: Run) => void }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function stop() {
    setAsking(false);
    setBusy(true);
    setError("");
    try {
      onRun(await api.cancelRun(run.id));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button
        type="button"
        disabled={busy}
        onClick={() => setAsking(true)}
        className="plain-button self-start underline underline-offset-4"
      >
        {busy ? "Stopping..." : "Stop this build"}
      </button>
      <ErrorNote>{error}</ErrorNote>
      <ConfirmDialog
        open={asking}
        title="Stop this build?"
        confirmLabel="Stop build"
        cancelLabel="Keep building"
        onConfirm={stop}
        onCancel={() => setAsking(false)}
      >
        The team will stop working on this request. Anything built by earlier requests stays as it is.
      </ConfirmDialog>
    </>
  );
}
