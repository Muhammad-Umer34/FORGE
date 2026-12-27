"use client";

import { Mail } from "lucide-react";
import { useState, type ReactNode } from "react";
import { errorText } from "@/lib/api";
import { AuthCard } from "./AuthCard";
import { Button, ErrorNote } from "./ui";

/** Shown after an email went out: what to do with it, and a way to get another one. */
export function CheckEmail({
  lead,
  lasts,
  foot,
  onAgain,
}: {
  lead: ReactNode;
  /** How long the link works, such as "24 hours". */
  lasts: string;
  foot: ReactNode;
  onAgain: () => Promise<unknown>;
}) {
  const [busy, setBusy] = useState(false);
  const [again, setAgain] = useState(false);
  const [error, setError] = useState("");

  async function send() {
    setBusy(true);
    setAgain(false);
    setError("");
    try {
      await onAgain();
      setAgain(true);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Check your email" lead={lead} foot={foot}>
      <p className="flex gap-2.5 rounded-lg bg-paper px-3.5 py-3">
        <Mail aria-hidden className="mt-1 size-4 shrink-0" />
        The link works once and stops working after {lasts}.
      </p>
      <ErrorNote>{error}</ErrorNote>
      <Button busy={busy} onClick={send}>
        Send the link again
      </Button>
      <p role="status" className="hint empty:hidden">
        {again && "Done. If it does not arrive in a few minutes, look in your spam folder. We send at most 3 an hour."}
      </p>
    </AuthCard>
  );
}
