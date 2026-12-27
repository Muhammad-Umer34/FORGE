import type { Project } from "./types";

/** 84 -> "1:24" */
export function clock(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export function money(usd: number): string {
  return `$${usd.toFixed(4)}`;
}

export function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

export function relativeTime(iso: string, now = Date.now()): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.floor((now - then) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${plural(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${plural(hours, "hour")} ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${plural(days, "day")} ago`;
  return new Date(then).toLocaleDateString();
}

export type Tone = "ok" | "warn" | "bad" | "busy" | "neutral";

export function siteStatus(project: Pick<Project, "last_status" | "built">): { label: string; tone: Tone } {
  switch (project.last_status) {
    case "queued":
    case "running":
      return { label: "Building", tone: "busy" };
    case "waiting":
      return { label: "Waiting for you", tone: "warn" };
    case "failed":
      return { label: "Could not build", tone: "bad" };
    case "cancelled":
      return { label: "Stopped", tone: "neutral" };
    default:
      return project.built ? { label: "Ready", tone: "ok" } : { label: "Not built yet", tone: "neutral" };
  }
}

const ROLE_NAMES: Record<string, string> = {
  router: "Understanding the request",
  planner: "Planning",
  builder: "Building",
  qa: "Testing",
  reviewer: "Reviewing",
};

export function roleName(role: string): string {
  return ROLE_NAMES[role] ?? role;
}
