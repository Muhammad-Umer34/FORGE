"use client";

import { Lock } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, errorText } from "@/lib/api";
import type { Health } from "@/lib/types";
import { AuthCard, Field } from "./AuthCard";
import { CheckEmail } from "./CheckEmail";
import { ForgotForm } from "./ForgotForm";
import { Button, ErrorNote } from "./ui";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const registering = mode === "register";
  const [health, setHealth] = useState<Health | null>(null);
  const [email, setEmail] = useState("");
  const [stopped, setStopped] = useState<"" | "unconfirmed" | "locked">("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!registering) return;
    let active = true;
    api
      .health()
      .then((result) => active && setHealth(result))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [registering]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "");
    setBusy(true);
    setError("");
    try {
      if (registering) {
        const made = await api.register({
          name: text("name").trim(),
          email: email.trim(),
          password: text("password"),
          invite: text("invite").trim(),
        });
        if ("confirm_email" in made) return setStopped("unconfirmed");
      } else {
        await api.login({ email: email.trim(), password: text("password") });
      }
      router.replace("/");
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      if (!registering && status === 403) return setStopped("unconfirmed");
      if (!registering && status === 423) return setStopped("locked");
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const startAgain = () => setStopped("");

  if (stopped === "unconfirmed") {
    return (
      <CheckEmail
        lead={
          <>
            We sent a link to <strong className="text-ink">{email.trim()}</strong>. Open it to confirm your address.
          </>
        }
        lasts="24 hours"
        onAgain={() => api.resendConfirm(email.trim())}
        foot={
          registering ? (
            <>
              Wrong address?{" "}
              <button type="button" onClick={startAgain} className="link">
                Start again
              </button>
            </>
          ) : (
            <button type="button" onClick={startAgain} className="link">
              Back to sign in
            </button>
          )
        }
      />
    );
  }

  if (stopped === "locked") {
    return (
      <ForgotForm
        title="Sign in"
        lead="Pick up where you left your sites."
        email={email}
        submitLabel="Reset my password"
        notice={
          <p role="alert" className="flex gap-2.5 rounded-lg bg-bad-soft px-3.5 py-3 text-bad">
            <Lock aria-hidden className="mt-1 size-4 shrink-0" />
            Too many wrong passwords. Try again in 15 minutes, or reset your password now.
          </p>
        }
        onBack={startAgain}
      />
    );
  }

  return (
    <AuthCard
      title={registering ? "Create your account" : "Sign in"}
      lead={
        !registering
          ? "Pick up where you left your sites."
          : health?.first_account
            ? "This is the first account, so it becomes the team owner."
            : health?.invite_needed
              ? "You need an invite code to join."
              : "Describe a website and a team of AI agents builds it."
      }
      foot={
        <>
          {registering ? "Already have an account? " : "New to Forge? "}
          <Link href={registering ? "/login" : "/register"} className="link">
            {registering ? "Sign in" : "Create an account"}
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-5">
        {registering && <Field label="Your name" name="name" autoComplete="name" maxLength={80} />}
        <Field
          label="Email"
          name="email"
          type="email"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          hint={registering && health?.email_ready ? "We send a link here to confirm it is yours." : undefined}
        />
        <Field
          label="Password"
          name="password"
          type="password"
          autoComplete={registering ? "new-password" : "current-password"}
          minLength={registering ? 8 : undefined}
          hint={registering ? "At least 8 characters." : undefined}
          beside={
            !registering && (
              <Link href="/forgot" className="link">
                Forgot password?
              </Link>
            )
          }
        />
        {registering && health?.invite_needed && <Field label="Invite code" name="invite" autoComplete="off" />}
        {registering && (
          <p className="hint">
            This is a study project. What you ask it to build is sent to an AI service, so use made-up details, never
            real personal data.
          </p>
        )}
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" busy={busy}>
          {registering ? "Create account" : "Sign in"}
        </Button>
      </form>
    </AuthCard>
  );
}
