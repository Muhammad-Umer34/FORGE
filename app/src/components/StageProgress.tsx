import { Check, X } from "lucide-react";
import { deriveStages, type StageState } from "@/lib/runs";
import type { Activity, Run } from "@/lib/types";

const STATE_TEXT: Record<StageState, string> = {
  waiting: "not started",
  active: "in progress",
  done: "done",
  stopped: "stopped here",
};

const MARK: Record<StageState, string> = {
  waiting: "border-2 border-edge",
  active: "border-5 border-ember",
  done: "bg-ok text-white",
  stopped: "bg-bad text-white",
};

export function StageProgress({ items, run }: { items: Activity[]; run: Run }) {
  return (
    <ol aria-label="Build progress" className="mx-auto flex w-full max-w-[620px]">
      {deriveStages(items, run).map((stage) => (
        <li
          key={stage.id}
          className={`flex flex-1 flex-col items-center gap-1.5 text-xs font-semibold @sm:text-[13px] ${
            stage.state === "waiting" ? "text-muted" : stage.state === "stopped" ? "text-bad" : "text-ink"
          }`}
        >
          <span aria-hidden className={`grid size-5 place-items-center rounded-full ${MARK[stage.state]}`}>
            {stage.state === "done" && <Check className="size-3.5" strokeWidth={3} />}
            {stage.state === "stopped" && <X className="size-3.5" strokeWidth={3} />}
          </span>
          {stage.label}
          <span className="sr-only">
            : {stage.state === "active" && run.status === "waiting" ? "waiting for you" : STATE_TEXT[stage.state]}
          </span>
        </li>
      ))}
    </ol>
  );
}
