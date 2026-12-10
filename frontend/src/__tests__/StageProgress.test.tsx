import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StageProgress } from "@/components/clarification/StageProgress";
import { progressOf } from "@/services/requests";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("StageProgress (D-451)", () => {
  it("shows one honest line while no progress event has come", () => {
    render(<StageProgress kind="confirm" />);
    expect(screen.getByRole("status").textContent).toContain("Planning your site");
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("shows the backend's own step with its count", () => {
    render(<StageProgress kind="approve" step={{ label: "Writing your pages", done: 2, total: 5 }} />);
    expect(screen.getByRole("status").textContent).toContain("Writing your pages (3 of 5)");
  });

  it("shows the time so far only after a few seconds", () => {
    vi.useFakeTimers();
    render(<StageProgress kind="message" />);
    expect(screen.getByRole("status").textContent).not.toMatch(/\d+ s/);
    act(() => { vi.advanceTimersByTime(6000); });
    expect(screen.getByRole("status").textContent).toMatch(/6 s/);
  });
});

describe("progressOf", () => {
  it("reads only progress events", () => {
    expect(progressOf({ type: "progress", label: "Checking", done: 1, total: 3 })).toEqual({ label: "Checking", done: 1, total: 3 });
    expect(progressOf({ message: "a log line" })).toBeNull();
  });
});
