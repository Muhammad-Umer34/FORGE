"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api, errorText, linkToken } from "@/lib/api";
import { AuthCard, Field } from "./AuthCard";
import { Button, ErrorNote } from "./ui";

/** Opened from the reset email. */
export function ResetForm() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (password !== form.get("repeat")) return setError("The two passwords are not the same.");
    setBusy(true);
    setError("");
    try {
      await api.resetPassword(linkToken(), password);
      router.replace("/");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard
      title="Choose a new password"
      lead="This signs you out on every other device."
      foot={
        <Link href="/login" className="link">
          Back to sign in
        </Link>
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field
          label="New password"
          name="password"
          type="password"
          autoComplete="new-password"
          minLength={8}
          hint="At least 8 characters."
        />
        <Field label="Repeat new password" name="repeat" type="password" autoComplete="new-password" />
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" busy={busy}>
          Save and sign in
        </Button>
        {error && (
          <Link href="/forgot" className="link self-center">
            Send me a new link
          </Link>
        )}
      </form>
    </AuthCard>
  );
}
