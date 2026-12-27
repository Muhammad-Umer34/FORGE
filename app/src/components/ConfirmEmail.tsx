"use client";

import Link from "next/link";
import { useState } from "react";
import { api, errorText, linkToken } from "@/lib/api";
import { AuthCard } from "./AuthCard";
import { Button, ErrorNote } from "./ui";

/** Opened from the confirmation email. A button, so a mail scanner that opens the link does not use it up. */
export function ConfirmEmail() {
  const [state, setState] = useState<"" | "busy" | "done">("");
  const [error, setError] = useState("");

  async function confirm() {
    setState("busy");
    setError("");
    try {
      await api.confirmEmail(linkToken());
      setState("done");
    } catch (e) {
      setError(errorText(e));
      setState("");
    }
  }

  const signIn = (
    <Link href="/login" className="link">
      {state === "done" ? "Sign in" : "Back to sign in"}
    </Link>
  );

  if (state === "done") {
    return <AuthCard title="Your email is confirmed" lead="Sign in to build your first site." foot={signIn} />;
  }
  return (
    <AuthCard title="Confirm your email" lead="One click, and your account is ready." foot={signIn}>
      <ErrorNote>{error}</ErrorNote>
      {error && <p className="hint">Sign in with your password to get a new link.</p>}
      <Button variant="primary" busy={state === "busy"} onClick={confirm}>
        Confirm my email
      </Button>
    </AuthCard>
  );
}
