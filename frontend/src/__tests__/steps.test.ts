import { describe, expect, it } from "vitest";
import { STEPS, stepEyebrow, stepNumber } from "@/components/clarification/steps";

describe("the studio steps (D-450)", () => {
  it("has five steps numbered once, in order", () => {
    expect(STEPS.map((s) => s.id)).toEqual(["describe", "answer", "confirm", "plan", "build"]);
    expect(STEPS.map((s) => stepNumber(s.id))).toEqual([1, 2, 3, 4, 5]);
  });

  it("writes the eyebrow from the same list", () => {
    expect(stepEyebrow("confirm")).toBe("Step 3 of 5 · Confirm");
    expect(stepEyebrow("build", "Your site")).toBe("Step 5 of 5 · Your site");
  });
});
