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

  it("tells a tester why there is no button", async () => {
    answer({ ...WAITING, can_push: false, problem: "Only team members can put a database live." });
    render(<DatabaseCard projectId="p1" />);
    expect(await screen.findByText("Only team members can put a database live.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Put the database live" })).not.toBeInTheDocument();
  });
});
