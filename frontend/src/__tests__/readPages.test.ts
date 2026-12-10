import { describe, expect, it, vi } from "vitest";
import { DataPage, DataRow, readPages } from "@/services/siteData";

const row = (id: string): DataRow => ({ id, created_at: "2026-12-11", is_sample: false });
const page = (ids: string[], more: boolean): DataPage => ({ rows: ids.map(row), more, names: {} });

describe("Site data paging (D-455)", () => {
  it("merges the pages shown so far into one list", async () => {
    const read = vi.fn((p: number) => Promise.resolve([page(["a", "b"], true), page(["c"], true), page(["d"], false)][p]));
    const out = await readPages(read, 2);
    expect(out.rows.map((r) => r.id)).toEqual(["a", "b", "c"]);
    expect(out.more).toBe(true);
  });

  it("stops early when a page says there is nothing more", async () => {
    const read = vi.fn((p: number) => Promise.resolve([page(["a"], false), page(["b"], false)][p]));
    const out = await readPages(read, 5);
    expect(read).toHaveBeenCalledTimes(1);
    expect(out.rows.map((r) => r.id)).toEqual(["a"]);
    expect(out.more).toBe(false);
  });
});
