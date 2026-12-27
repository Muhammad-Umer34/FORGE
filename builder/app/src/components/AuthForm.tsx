"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState, type FormEvent, type InputHTMLAttributes } from "react";
import { api, errorText } from "@/lib/api";
import type { Health } from "@/lib/types";
import { Button, ErrorNote } from "./ui";

function Field({ label, hint, ...input }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block font-medium">
        {label}
      </label>
      <input id={id} required className="field" aria-describedby={hint ? `${id}-hint` : undefined} {...input} />
      {hint && (
        <p id={`${id}-hint`} className="hint mt-1.5">
          {hint}
        </p>
      )}
    </div>
  );
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const registering = mode === "register";
  const [health, setHealth] = useState<Health | null>(null);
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
        await api.register({
          name: text("name").trim(),
          email: text("email").trim(),
          password: text("password"),
          invite: text("invite").trim(),
        });
      } else {
        await api.login({ email: text("email").trim(), password: text("password") });
      }
      router.replace("/");
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <main className="flex flex-1 items-center justify-center px-4 py-12">
      <div className="w-full max-w-md">
        <p className="text-center text-2xl font-semibold tracking-tight">
          <span aria-hidden className="mr-2 inline-block size-3 rounded-full bg-ember" />
          Forge
        </p>
        <p className="mt-2 text-center text-muted">
          Describe a website in your own words and a team of AI agents builds it for you.
        </p>

        <div className="card mt-8 p-6 sm:p-8">
          <h1 className="text-xl font-semibold">{registering ? "Create your account" : "Sign in"}</h1>
          {registering && health?.first_account && (
            <p className="mt-3 rounded-lg bg-warn-soft px-3 py-2.5 text-warn">
              This is the first account, so it becomes the team owner.
            </p>
          )}

          <form onSubmit={submit} className="mt-6 flex flex-col gap-5">
            {registering && <Field label="Your name" name="name" autoComplete="name" />}
            <Field label="Email" name="email" type="email" autoComplete="email" />
            <Field
              label="Password"
              name="password"
              type="password"
              autoComplete={registering ? "new-password" : "current-password"}
              minLength={registering ? 8 : undefined}
              hint={registering ? "At least 8 characters." : undefined}
            />
            {registering && health?.invite_needed && (
              <Field
                label="Invite code"
                name="invite"
                autoComplete="off"
                hint="You need an invite to join. Ask the person who runs this studio for the code."
              />
            )}
            {registering && (
              <p className="hint">
                This is a study project. What you ask it to build is sent to an AI service, so use made-up details in
                your requests, never real personal data.
              </p>
            )}
            <ErrorNote>{error}</ErrorNote>
            <Button type="submit" variant="primary" busy={busy}>
              {registering ? "Create account" : "Sign in"}
            </Button>
          </form>
        </div>

        <p className="mt-6 text-center text-muted">
          {registering ? "Already have an account? " : "New to Forge? "}
          <Link href={registering ? "/login" : "/register"} className="font-medium text-ember-dark underline underline-offset-4">
            {registering ? "Sign in" : "Create an account"}
          </Link>
        </p>
      </div>
    </main>
  );
}
