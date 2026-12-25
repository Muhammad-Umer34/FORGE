import { describe, expect, it } from "vitest";
import { deriveStages } from "@/lib/runs";
import type { Stage } from "@/lib/types";

const at = (...stages: ("" | Stage)[]) => stages.map((stage) => ({ stage }));
const states = (result: ReturnType<typeof deriveStages>) => result.map((s) => s.state);

describe("deriveStages", () => {
  it("shows a change request as understand, build, review", () => {
    const result = deriveStages(at("understand", "build"), { status: "running", mode: "full", kind: "edit" });
    expect(result.map((s) => s.id)).toEqual(["understand", "build", "review"]);
    expect(states(result)).toEqual(["done", "active", "waiting"]);
  });

  it("shows every step as waiting before anything has happened", () => {
    const result = deriveStages([], { status: "queued", mode: "full" });
    expect(result.map((s) => s.label)).toEqual(["Understand", "Plan", "Build", "Test", "Review"]);
    expect(states(result)).toEqual(["waiting", "waiting", "waiting", "waiting", "waiting"]);
  });

  it("marks the newest item's stage as active and earlier stages as done", () => {
    const result = deriveStages(at("understand", "plan", "build", "build"), { status: "running", mode: "full" });
    expect(states(result)).toEqual(["done", "done", "active", "waiting", "waiting"]);
  });

  it("ignores items without a stage when finding the current step", () => {
    const result = deriveStages(at("understand", "plan", ""), { status: "waiting", mode: "full" });
    expect(states(result)).toEqual(["done", "active", "waiting", "waiting", "waiting"]);
  });

  it("marks every step done when the build succeeded", () => {
    const result = deriveStages(at("understand", "build"), { status: "done", mode: "full" });
    expect(states(result)).toEqual(["done", "done", "done", "done", "done"]);
  });

  it("marks where a failed or stopped build ended and leaves later steps waiting", () => {
    const items = at("understand", "plan", "build", "test");
    expect(states(deriveStages(items, { status: "failed", mode: "full" }))).toEqual([
      "done",
      "done",
      "done",
      "stopped",
      "waiting",
    ]);
    expect(states(deriveStages(at("understand"), { status: "cancelled", mode: "full" }))[0]).toBe("stopped");
  });

  it("shows only the Build step for quick builds", () => {
    expect(deriveStages([], { status: "running", mode: "single-agent" })).toEqual([
      { id: "build", label: "Build", state: "waiting" },
    ]);
    expect(states(deriveStages(at("build"), { status: "running", mode: "single-agent" }))).toEqual(["active"]);
    expect(states(deriveStages(at("build"), { status: "done", mode: "single-agent" }))).toEqual(["done"]);
  });
});
