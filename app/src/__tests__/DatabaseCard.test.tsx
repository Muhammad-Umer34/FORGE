import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DatabaseCard } from "@/components/DatabaseCard";
import type { SiteDatabase } from "@/lib/types";

const WAITING: SiteDatabase = {
  has_database: true,
  rules: ["Notes: each person sees and changes only their own."],
  can_push: true,
  applied: [],
  pending: ["20260101000000_notes.sql"],
  problem: "",
  connected: false,
  sql: [],
  approval: "abc",
  supabase: { available: false, linked: false, dashboard: "" },
};
const LINKED: SiteDatabase = {
  ...WAITING,
  sql: [{ name: "20260101000000_notes.sql", sql: "CREATE TABLE notes (id int);" }],
  supabase: { available: true, linked: true, dashboard: "" },
};

function answer(...replies: SiteDatabase[]) {
  const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(replies.shift()), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("DatabaseCard", () => {
  it("shows nothing for a site without saved data", async () => {
    const fetchMock = answer({ ...WAITING, has_database: false });
    const { container } = render(<DatabaseCard projectId="p1" />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the rules, and sends the database only after the team member confirms", async () => {
    const fetchMock = answer(WAITING, { ...WAITING, pending: [], applied: WAITING.pending, can_push: false, connected: true });
    render(<DatabaseCard projectId="p1" />);
    expect(await screen.findByText("Notes: each person sees and changes only their own.")).toBeInTheDocument();
    expect(screen.getByText(/1 database change is tested and waiting/)).toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Put the database live" }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Put it live" }));
    expect(fetchMock).toHaveBeenLastCalledWith(
      "http://localhost:8000/api/projects/p1/database/push",
      expect.objectContaining({ method: "POST" }),
    );
    expect(await screen.findByText(/Done\. The database is live and up to date/)).toBeInTheDocument();
  });

  it("offers to connect Supabase before anything can go live", async () => {
    answer({ ...WAITING, can_push: false, supabase: { available: true, linked: false, dashboard: "" } });
    render(<DatabaseCard projectId="p1" />);
    expect(await screen.findByRole("link", { name: "Connect Supabase" })).toHaveAttribute(
      "href",
      "http://localhost:8000/api/supabase/connect?project_id=p1",
    );
    expect(screen.queryByRole("button", { name: "Put the database live" })).not.toBeInTheDocument();
  });

  it("shows the SQL and sends back the approval for exactly that SQL", async () => {
    const live = { ...LINKED, pending: [], sql: [], applied: LINKED.pending, can_push: false, connected: true };
    const fetchMock = answer(LINKED, live);
    render(<DatabaseCard projectId="p1" />);
    expect(await screen.findByText("CREATE TABLE notes (id int);")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Put the database live" }));
    await user.click(screen.getByRole("button", { name: "Put it live" }));
    expect(fetchMock).toHaveBeenLastCalledWith(
      "http://localhost:8000/api/projects/p1/database/push",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ approval: "abc" }) }),
    );
    expect(await screen.findByText(/Done\. The database is live and up to date/)).toBeInTheDocument();
  });

  it("says once that Supabase was not approved", async () => {
    window.history.replaceState(null, "", "/projects/p1?supabase=refused");
    answer({ ...WAITING, can_push: false, supabase: { available: true, linked: false, dashboard: "" } });
    render(<DatabaseCard projectId="p1" />);
    await screen.findByRole("link", { name: "Connect Supabase" });
    expect(screen.getByText(/was not approved/)).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });

  it("disconnects only after a confirmation", async () => {
    const fetchMock = vi.fn().mockImplementation(
      async (url: string) =>
        new Response(JSON.stringify(url.endsWith("disconnect") ? { ok: true } : LINKED), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<DatabaseCard projectId="p1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Disconnect Supabase" }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Disconnect" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith("http://localhost:8000/api/supabase/disconnect", expect.objectContaining({ method: "POST" })),
    );
  });

  it("tells a tester why there is no button", async () => {
    answer({ ...WAITING, can_push: false, problem: "Only team members can put a database live." });
    render(<DatabaseCard projectId="p1" />);
    expect(await screen.findByText("Only team members can put a database live.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Put the database live" })).not.toBeInTheDocument();
  });
});
