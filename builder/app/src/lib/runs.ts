import type { Activity, BuildMode, Run, RunStatus, Stage } from "./types";

export const STAGES: { id: Stage; label: string }[] = [
  { id: "understand", label: "Understand" },
  { id: "plan", label: "Plan" },
  { id: "build", label: "Build" },
  { id: "test", label: "Test" },
  { id: "review", label: "Review" },
];

export type StageState = "waiting" | "active" | "done" | "stopped";

/** The agents are working: live updates are flowing. */
export function isLive(status: RunStatus): boolean {
  return status === "queued" || status === "running";
}

/** Not finished yet: working, or waiting for the owner. */
export function isBusy(status: RunStatus): boolean {
  return isLive(status) || status === "waiting";
}

export function toBuildMode(mode: Run["mode"]): BuildMode {
  return mode === "single-agent" ? "quick" : "full";
}

/**
 * Turns the activity so far into the state of each step.
 * The current step is the stage of the newest item. Steps before it are done.
 * When the build succeeds every step is done; when it fails or is stopped,
 * the current step is marked "stopped" and later steps stay "waiting".
 * Quick builds only have the Build step. A change to an existing site is
 * understood, built and reviewed: it has no plan and no test round.
 */
export function deriveStages(
  items: Pick<Activity, "stage">[],
  run: Pick<Run, "status" | "mode"> & { kind?: Run["kind"] },
): { id: Stage; label: string; state: StageState }[] {
  const shown: Stage[] | null =
    run.mode === "single-agent" ? ["build"] : run.kind === "edit" ? ["understand", "build", "review"] : null;
  const stages = shown ? STAGES.filter((s) => shown.includes(s.id)) : STAGES;
  const newest = items.findLast((item) => item.stage !== "")?.stage;
  const current = stages.findIndex((s) => s.id === newest);
  const halted = run.status === "failed" || run.status === "cancelled";

  return stages.map((stage, index) => {
    let state: StageState = "waiting";
    if (run.status === "done" || index < current) state = "done";
    else if (index === current) state = halted ? "stopped" : isBusy(run.status) ? "active" : "done";
    return { ...stage, state };
  });
}
