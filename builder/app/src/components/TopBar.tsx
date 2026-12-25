"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { User } from "@/lib/types";
import { Button, ErrorNote } from "./ui";

export function TopBar({ user }: { user: User }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await api.logout();
      router.replace("/login");
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <header className="border-b border-line bg-white">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3">
        <p className="mr-auto text-lg font-semibold tracking-tight">
          <span aria-hidden className="mr-2 inline-block size-2.5 rounded-full bg-ember" />
          Forge
        </p>
        {user.builds_left_today !== null && (
          <p className="text-sm text-muted">
            {user.builds_left_today} of {user.builds_per_day} builds left today
          </p>
        )}
        <p className="text-sm font-medium">{user.name}</p>
        <Button onClick={signOut} busy={busy} className="!px-3 !py-1.5 text-sm">
          Sign out
        </Button>
      </div>
      {error && (
        <div className="mx-auto max-w-5xl px-4 pb-3">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
    </header>
  );
}
