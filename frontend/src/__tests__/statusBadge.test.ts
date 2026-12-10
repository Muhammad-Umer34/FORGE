import { describe, expect, it } from "vitest";
import { statusBadge } from "@/components/clarification/RequestHistory";

describe("history badges (D-451)", () => {
  it("says what each status means to the owner", () => {
    expect(statusBadge("built").text).toBe("Site built");
    expect(statusBadge("planned").text).toBe("Building your site");
    expect(statusBadge("planning").text).toBe("Planning your site");
    expect(statusBadge("failed").text).toBe("Stopped (our fault)");
    expect(statusBadge("needs_clarification").text).toBe("Waiting for your reply");
  });

  it("gives an unknown status a neutral badge instead of crashing", () => {
    expect(statusBadge("something_new").text).toBe("Open it to see");
  });
});
