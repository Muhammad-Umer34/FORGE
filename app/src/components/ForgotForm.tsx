"use client";

import Link from "next/link";
import { useState, type FormEvent, type ReactNode } from "react";
import { api, errorText } from "@/lib/api";
import { AuthCard, Field } from "./AuthCard";
import { CheckEmail } from "./CheckEmail";
import { Button, ErrorNote } from "./ui";

/** Asks for the reset email. The locked sign-in screen uses it too, with its own words and the address filled in. */
export function ForgotForm({
  title = "Reset your password",
  lead = "Enter your email and we will send you a link to choose a new one.",
  submitLabel = "Send reset link",
  email: startEmail = "",
  notice,
  onBack,
}: {
  title?: string;
  lead?: string;
  submitLabel?: string;
  email?: string;
  notice?: ReactNode;
  onBack?: () => void;
}) {
  const [email, setEmail] = useState(startEmail);
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.forgotPassword(email.trim());
      setSent(true);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const back = onBack ? (
    <button type="button" onClick={onBack} className="link">
      Back to sign in
    </button>
  ) : (
    <Link href="/login" className="link">
      Back to sign in
    </Link>
  );

  if (sent) {
    return (
      <CheckEmail
        lead={
          <>
            If <strong className="text-ink">{email.trim()}</strong> has an account, a link to choose a new password is on
            its way.
          </>
        }
        lasts="30 minutes"
        foot={back}
        onAgain={() => api.forgotPassword(email.trim())}
      />
    );
  }

  return (
    <AuthCard title={title} lead={lead} foot={back}>
      {notice}
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field label="Email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" busy={busy}>
          {submitLabel}
        </Button>
      </form>
    </AuthCard>
  );
}
