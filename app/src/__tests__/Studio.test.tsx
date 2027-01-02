import { render, screen, waitFor, within } from "@testing-library/react";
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
  plan_changes_left: 1, buttons: [], summary: "", failure: "", result: null, requests: 0, tokens: 0, cost_usd: 0, seconds: 0, created_at: "",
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
      : path.endsWith("/cost") ? []
      : path.endsWith("/database") ? { has_database: false }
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

  it("opens the admin panel of the preview in a new tab with a fresh link", async () => {
    const tab = { opener: {}, location: { replace: vi.fn() }, close: vi.fn() };
    const open_ = vi.fn<() => typeof tab | null>(() => tab);
    vi.stubGlobal("open", open_);
    const site = { ...PROJECT, built: true, preview_url: "http://p-p1.localhost:8100", admin: true };
    const { user, fetchMock } = open(site, [BUILT]);
    const button = await screen.findByRole("button", { name: "Open admin panel" });
    const before = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, ...rest: unknown[]) =>
      url.endsWith("/p1/admin") ? new Response(JSON.stringify({ url: "http://p-p1.localhost:8100/admin#open=abc" }), { status: 200 }) : before(url, ...rest));
    await user.click(button);
    expect(tab.location.replace).toHaveBeenCalledWith("http://p-p1.localhost:8100/admin#open=abc");
    expect(tab.opener).toBeNull();

    fetchMock.mockImplementation(async () => new Response(JSON.stringify({ detail: "This site has no admin panel in its preview." }), { status: 409 }));
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("no admin panel");
    expect(tab.close).toHaveBeenCalledOnce();

    open_.mockReturnValue(null);
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("blocked");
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

  const SITE: Project = { ...PROJECT, built: true, preview_url: "http://p-p1.localhost:8100" };
  const ANSWER: Run = {
    ...BUILT, id: "r3", kind: "question", status: "answered", version: "", message: "How do I save orders?", summary: "Connect first.",
    buttons: ["open_details", "connect_supabase", "download"],
  };

  it("asks to connect Supabase once, under the newest finished build, until the site has a database", async () => {
    open({ ...SITE, connect: "first" }, [BUILT, EDIT]);
    const link = await screen.findByRole("link", { name: "Connect Supabase" });
    expect(link).toHaveAttribute("href", "http://localhost:8000/api/supabase/connect?project_id=p1");
    expect(screen.getByRole("article", { name: "Request: Green button" })).toContainElement(link);
  });

  it.each(["", "again"] as const)("does not ask to connect when the state is '%s'", async (connect) => {
    open({ ...SITE, connect }, [BUILT, EDIT]);
    await screen.findByText("The button is green.");
    expect(screen.queryByRole("link", { name: "Connect Supabase" })).not.toBeInTheDocument();
  });

  it("shows the buttons of the newest answer only", async () => {
    open({ ...SITE, connect: "again" }, [BUILT, { ...ANSWER, id: "r2", message: "Older question", buttons: ["open_code"] }, ANSWER]);
    const answer = within(await screen.findByRole("article", { name: "Request: How do I save orders?" }));
    expect(answer.getByRole("link", { name: "Connect Supabase" })).toBeInTheDocument();
    expect(answer.getByRole("link", { name: "Download zip" })).toHaveAttribute("href", "http://localhost:8000/api/projects/p1/zip");
    expect(screen.queryByRole("button", { name: "Open Details" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open Code" })).not.toBeInTheDocument();
  });

  it("shows the button for the part of a change that the owner does in FORGE", async () => {
    open(SITE, [BUILT, { ...EDIT, buttons: ["download"] }]);
    expect(within(await screen.findByRole("article", { name: "Request: Green button" })).getByRole("link", { name: "Download zip" })).toBeInTheDocument();
  });

  it("opens the tab an answer names, and drops Connect Supabase once the account is connected", async () => {
    Element.prototype.scrollIntoView = vi.fn();
    const { user } = open({ ...SITE, connect: "" }, [BUILT, ANSWER]);
    await user.click(await screen.findByRole("button", { name: "Open Details" }));
    expect(screen.getByRole("button", { name: "Details" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("link", { name: "Connect Supabase" })).not.toBeInTheDocument();
  });
});
