import { Check } from "lucide-react";
import { clock } from "@/lib/format";
import type { Run } from "@/lib/types";

/** How a finished request ended. The first build shows its test results; a change is one line. Costs are in Details. */
export function ResultCard({ run }: { run: Run }) {
  if (run.kind === "edit" || run.kind === "restore") {
    return (
      <p className="flex gap-2">
        <Check aria-hidden className="mt-0.5 size-5 shrink-0 text-ok" />
        <span className="min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]">
          {run.kind === "restore" ? "Done. You are back on the earlier version." : run.summary || "Done."}
        </span>
      </p>
    );
  }

  const result = run.result;
  const stats: { label: string; value: string; help: string }[] = [];
  if (result && result.tests_passed !== null && result.tests_total !== null) {
    stats.push({
      label: "Test steps passed",
      value: `${result.tests_passed} of ${result.tests_total}`,
      help: "How many of the planned checks the site passed when it was tried in a real browser.",
    });
  }
  if (result && result.look_score !== null) {
    stats.push({
      label: "Look",
      value: `${result.look_score} of 5`,
      help: "The reviewer's score for how the site looks, from 1 (poor) to 5 (excellent).",
    });
  }
  if (result) {
    stats.push({
      label: "Accessibility issues",
      value: String(result.accessibility_serious),
      help: "Serious problems that would make the site hard to use for people with disabilities. 0 is best.",
    });
  }
  stats.push({ label: "Build time", value: clock(run.seconds), help: "How long this build took, in minutes and seconds." });

  return (
    <div className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-lg font-bold text-ok">
        <Check aria-hidden className="size-5" strokeWidth={2.5} /> Your site is ready
      </h2>
      {run.summary && <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{run.summary}</p>}
      <dl className="grid grid-cols-2 gap-3">
        {stats.map((stat) => (
          <div key={stat.label} title={stat.help}>
            <dt className="text-sm text-muted">{stat.label}</dt>
            <dd className="text-lg font-semibold">{stat.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
