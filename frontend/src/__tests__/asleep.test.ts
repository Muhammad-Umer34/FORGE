import { describe, expect, it } from "vitest";
import { asleepText } from "@/components/clarification/BuildPanel";

describe("an asleep preview (D-470)", () => {
  it("says why in the owner's words", () => {
    expect(asleepText("too_many_previews")).toContain("another site was opened");
    expect(asleepText("not_running")).toContain("restarted");
  });
});
