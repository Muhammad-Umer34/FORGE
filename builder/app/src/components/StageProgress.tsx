import { Check, Circle, CircleDot, X } from "lucide-react";
import { deriveStages, type StageState } from "@/lib/runs";
import type { Activity, Run } from "@/lib/types";
import { Spinner } from "./ui";

const STATE_TEXT: Record<StageState, string> = {
  waiting: "not started",
  active: "in progress",
  done: "done",
  stopped: "stopped here",
};

export function StageProgress({ items, run }: { items: Activity[]; run: Run }) {
  // While the build waits for the owner nothing is being worked on, so no spinner.
  const paused = run.status === "waiting";

  return (
    <ol aria-label="Build progress" className="flex flex-wrap gap-x-4 gap-y-2">
      {deriveStages(items, run).map((stage) => (
        <li
          key={stage.id}
          className={`flex items-center gap-1.5 text-sm font-medium ${
            stage.state === "waiting" ? "text-muted" : stage.state === "stopped" ? "text-bad" : "text-ink"
          }`}
        >
          {stage.state === "done" && <Check aria-hidden className="size-4 text-ok" />}
          {stage.state === "active" &&
            (paused ? <CircleDot aria-hidden className="size-4 text-warn" /> : <Spinner className="text-ember-deep" />)}
          {stage.state === "waiting" && <Circle aria-hidden className="size-4 text-line" />}
          {stage.state === "stopped" && <X aria-hidden className="size-4" />}
          {stage.label}
          <span className="sr-only">
            : {stage.state === "active" && paused ? "waiting for you" : STATE_TEXT[stage.state]}
          </span>
        </li>
      ))}
    </ol>
  );
}
