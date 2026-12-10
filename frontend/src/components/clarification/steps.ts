// The studio's steps, defined once (D-450). The header, every screen heading and the small-screen
// "Step n of 5" line all read from here, so the numbering can never disagree again.

export type Step = "describe" | "answer" | "confirm" | "plan" | "build";

export const STEPS: { id: Step; label: string }[] = [
  { id: "describe", label: "Describe" },
  { id: "answer", label: "Chat" },
  { id: "confirm", label: "Confirm" },
  { id: "plan", label: "Plan" },
  { id: "build", label: "Build" },
];

export function stepNumber(step: Step): number {
  return STEPS.findIndex((s) => s.id === step) + 1;
}

/** The small line above a screen's title, e.g. "Step 4 of 5 · Plan". `label` overrides the step's own name. */
export function stepEyebrow(step: Step, label?: string): string {
  const own = STEPS.find((s) => s.id === step)?.label ?? "";
  return `Step ${stepNumber(step)} of ${STEPS.length} · ${label ?? own}`;
}
