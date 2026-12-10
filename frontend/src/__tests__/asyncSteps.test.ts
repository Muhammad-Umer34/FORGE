// @vitest-environment node
// Background steps (D-470): the studio follows a step that answers at once, the events stream reconnects with
// Last-Event-ID, and a background "Update my site" ends with its result event. The backend is a fake fetch.
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiEvents } from "@/services/client";
import { settleRun } from "@/services/requests";
import { applyAndFollow } from "@/services/businessDetails";
import { RequestEnvelope } from "@/types/request";

const sse = (blocks: string[]) => new Response(blocks.join(""), { headers: { "Content-Type": "text/event-stream" } });
const line = (id: number, data: object) => `id: ${id}\ndata: ${JSON.stringify(data)}\n\n`;
const END = "event: end\ndata: {}\n\n";
const json = (body: object) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("the events stream", () => {
  it("reconnects after a cut with the last line's id and reads only what follows", async () => {
    vi.useFakeTimers();
    const asked: (string | null)[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      const last = new Headers(init.headers).get("Last-Event-ID");
      asked.push(last);
      return last ? sse([line(3, { n: 3 }), END]) : sse([line(1, { n: 1 }), line(2, { n: 2 })]);   // first one is cut
    }));
    const seen: unknown[] = [];
    const done = apiEvents("/events", (d) => seen.push(d.n));
    await vi.runAllTimersAsync();
    await done;
    expect(asked).toEqual([null, "2"]);
    expect(seen).toEqual([1, 2, 3]);
  });
});

describe("a background step", () => {
  it("is followed until it ends, then the request is read again", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/events")
      ? sse([line(1, { type: "progress", label: "Choosing pages", done: 0, total: 3 }), END])
      : json({ request_id: "r1", status: "awaiting_plan_approval", data: {} })));
    const steps: string[] = [];
    const first = { request_id: "r1", status: "planning", data: { message: "" } } as RequestEnvelope;
    const out = await settleRun("p1", first, (s) => steps.push(s.label));
    expect(out.status).toBe("awaiting_plan_approval");
    expect(steps).toEqual(["Choosing pages"]);
  });

  it("leaves a finished answer alone", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const env = { request_id: "r1", status: "awaiting_confirmation", data: {} } as unknown as RequestEnvelope;
    expect(await settleRun("p1", env, () => {})).toBe(env);
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe("Update my site in the background", () => {
  it("shows each step and returns the result event", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/events")
      ? sse([line(1, { type: "progress", label: "Putting your details in", done: 1, total: 4 }),
             line(2, { type: "result", ok: true, steps: ["Putting your details in"], checks: 3, built: true,
                       required_filled: 2, required_total: 2, sample_banner: false }), END])
      : json({ ok: true, status: "processing", request_id: "r1", steps: [] })));
    const seen: string[] = [];
    const out = await applyAndFollow("p1", (s) => seen.push(s));
    expect(seen).toEqual(["Putting your details in"]);
    expect(out.checks).toBe(3);
  });

  it("turns a failed result into an error with the backend's words", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/events")
      ? sse([line(1, { type: "result", ok: false, message: "This is a FORGE bug, not yours.", steps: [] }), END])
      : json({ ok: true, status: "processing", request_id: "r1", steps: [] })));
    await expect(applyAndFollow("p1", () => {})).rejects.toThrow("This is a FORGE bug, not yours.");
  });
});
