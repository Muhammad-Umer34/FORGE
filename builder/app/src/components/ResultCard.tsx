import { CircleCheck } from "lucide-react";
import { clock, money } from "@/lib/format";
import type { Run } from "@/lib/types";

export function ResultCard({ run }: { run: Run }) {
  const result = run.result;
  const stats: { label: string; value: string; help: string }[] = [];

  if (result && result.tests_passed !== null && result.tests_total !== null) {
    stats.push({
      label: "Tests passed",
      value: `${result.tests_passed} of ${result.tests_total}`,
      help: "How many of the planned checks the site passed when it was tried in a real browser.",
    });
  }
  if (result && result.look_score !== null) {
    stats.push({
      label: "Look",
      value: `${result.look_score}/5`,
      help: "The reviewer's score for how the site looks, from 1 (poor) to 5 (excellent).",
    });
  }
  if (result) {
    stats.push({
      label: "Serious accessibility problems",
      value: String(result.accessibility_serious),
      help: "Problems that would make the site hard to use for people with disabilities. 0 is best.",
    });
  }
  stats.push(
    { label: "Time", value: clock(run.seconds), help: "How long this build took, in minutes and seconds." },
    { label: "Cost", value: money(run.cost_usd), help: "What the AI models cost for this build, in US dollars." },
    { label: "AI requests", value: String(run.requests), help: "How many times the team asked an AI model for help." },
  );

  // Going back to an earlier version runs no AI: there is nothing to measure.
  const wentBack = run.kind === "restore";

  return (
    <div className="rounded-xl border border-ok/30 bg-ok-soft/60 p-4">
      <h3 className="flex items-center gap-2 font-semibold text-ok">
        <CircleCheck aria-hidden className="size-5" /> {wentBack ? "You are back on the earlier version" : "Your site is ready"}
      </h3>
      {run.summary && <p className="mt-2 whitespace-pre-wrap">{run.summary}</p>}
      <dl hidden={wentBack} className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:grid-cols-3">
        {stats.map((stat) => (
          <div key={stat.label} title={stat.help}>
            <dt className="text-muted">{stat.label}</dt>
            <dd className="font-semibold">{stat.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
