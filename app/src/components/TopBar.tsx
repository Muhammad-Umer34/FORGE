"use client";

import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { User } from "@/lib/types";
import { ErrorNote, Logo } from "./ui";

export function TopBar({ user }: { user: User }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await api.logout();
      // A full page load on purpose: Next would keep this person's sites in memory for whoever signs in next.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign("/login");
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <header className="border-b border-line bg-white">
      <div className="flex flex-wrap items-center gap-x-5.5 gap-y-1 px-5 py-2.5 sm:px-6">
        <p className="mr-auto">
          <Logo />
        </p>
        {user.builds_left_today !== null && (
          <p className="text-[15px] text-muted">
            {user.builds_left_today} of {user.builds_per_day} builds left today
          </p>
        )}
        <p className="text-[15px] font-semibold">{user.name}</p>
        <button type="button" onClick={signOut} disabled={busy} className="plain-button underline underline-offset-4">
          Sign out
        </button>
      </div>
      {error && (
        <div className="px-5 pb-3 sm:px-6">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
    </header>
  );
}
