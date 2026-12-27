import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Studio } from "@/components/Studio";
import type { Project, Run } from "@/lib/types";

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "p1" }) }));

const PROJECT: Project = {
  id: "p1", name: "Golden Crust", built: false, published_url: "", preview_url: "", created_at: "", updated_at: "", last_status: "",
};
const RUN: Run = {
  id: "r1", project_id: "p1", message: "A bakery site", status: "waiting", waiting: "questions", mode: "full", kind: "new_site",
  version: "", queue_position: 0, questions: [{ text: "What comes first?", options: ["Menu", "Map"] }], plan: null,
  plan_changes_left: 1, summary: "", failure: "", result: null, requests: 0, tokens: 0, cost_usd: 0, seconds: 0, created_at: "",
  finished_at: "",
};
const BUILT: Run = { ...RUN, status: "done", waiting: "", questions: [], version: "v1", summary: "One page." };
const EDIT: Run = { ...BUILT, id: "r2", kind: "edit", version: "v2", message: "Green button", summary: "The button is green." };

function open(project: Project, runs: Run[]) {
  const fetchMock = vi.fn().mockImplementation(async (url: string) => {
    const path = url.replace("http://localhost:8000", "");
    const id = path.split("/")[3];
    const body = path === "/api/me" ? { can_publish: true }
      : path === "/api/projects/p1" ? { project, runs }
      : path.includes("/activity") ? { run: runs.find((r) => r.id === id), items: [] }
      : { ...EDIT, id: "r9", kind: "restore", status: "queued" };
    return new Response(JSON.stringify(body), { status: 200 });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<Studio />);
  return { fetchMock, user: userEvent.setup() };
}

describe("Studio", () => {
  beforeEach(() => {
    vi.stubGlobal("EventSource", class { addEventListener() {} close() {} });
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
  });

  it("is only the conversation until the site exists", async () => {
    open(PROJECT, [{ ...RUN, id: "r0", message: "An attempt that failed", status: "failed" }, RUN]);
    expect(await screen.findByRole("heading", { name: "One quick question" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Stop this build" })).toHaveLength(1);
    expect(screen.queryByText("An attempt that failed")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Changes" })).not.toBeInTheDocument();
    expect(screen.queryByTitle("Preview of your site")).not.toBeInTheDocument();
  });

  it("puts the chat beside the finished site, and can hide it", async () => {
    const { user } = open({ ...PROJECT, built: true, preview_url: "http://p-p1.localhost:8100" }, [BUILT]);
    expect(await screen.findByRole("heading", { name: "Changes" })).toBeInTheDocument();
    expect(screen.getByTitle("Preview of your site")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo this change" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hide chat" }));
    expect(screen.queryByRole("heading", { name: "Changes" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show chat" }));
    expect(screen.getByRole("heading", { name: "Changes" })).toBeInTheDocument();
  });

  it("undoes the newest change by going back to the request before it", async () => {
    const { fetchMock, user } = open({ ...PROJECT, built: true, preview_url: "http://p-p1.localhost:8100" }, [BUILT, EDIT]);
    await user.click(await screen.findByRole("button", { name: "Undo this change" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        "http://localhost:8000/api/runs/r1/restore",
        expect.objectContaining({ method: "POST" }),
      ),
    );
  });

  it("does not offer undo for a change that left the site as it was", async () => {
    open({ ...PROJECT, built: true, preview_url: "http://p-p1.localhost:8100" }, [BUILT, { ...EDIT, version: "v1" }]);
    await screen.findByText("The button is green.");
    expect(screen.queryByRole("button", { name: "Undo this change" })).not.toBeInTheDocument();
  });
});
