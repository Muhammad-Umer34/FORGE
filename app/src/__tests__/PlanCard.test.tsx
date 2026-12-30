import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { RunBlock } from "@/components/RunBlock";
import type { Project, Run } from "@/lib/types";

const RUN: Run = {
  id: "r1",
  project_id: "p1",
  message: "A bakery site",
  status: "waiting",
  waiting: "plan",
  mode: "full",
  kind: "new_site",
  version: "",
  queue_position: 0,
  questions: [],
  plan: {
    pages: [{ title: "Home", route: "/", purpose: "Welcome visitors", sections: ["Hero", "Menu"] }],
    look: {
      tone: "Warm",
      primary: "#aa5500",
      secondary: "#223344",
      accent: "#ffcc00",
      background: "#ffffff",
      foreground: "#111111",
      heading_font: "Fraunces",
      body_font: "Inter",
    },
    tests: ["one", "two", "three", "four", "five"],
  },
  plan_changes_left: 1, buttons: [],
  summary: "",
  failure: "",
  result: null,
  requests: 0,
  tokens: 0,
  cost_usd: 0,
  seconds: 0,
  created_at: "2026-01-01T00:00:00Z",
  finished_at: "",
};

/** Renders the plan inside its request block, with the API answering every call with `reply`. */
function setup(run: Run, reply: Run = { ...run, status: "running", waiting: "" }, canGoBack = false) {
  const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify(reply), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  // The block follows the build live once it is running again; jsdom has no EventSource.
  vi.stubGlobal("EventSource", class { addEventListener() {} close() {} });
  const onRun = vi.fn();
  const view = render(
    <RunBlock run={run} project={{ id: "p1" } as Project} items={[]} isLast canGoBack={canGoBack} askToConnect={false} onRun={onRun} onActivity={vi.fn()} onOpen={vi.fn()} onRetry={vi.fn()} />,
  );
  return { fetchMock, onRun, user: userEvent.setup(), ...view };
}

const planCall = (approved: boolean, change: string) => [
  "http://localhost:8000/api/runs/r1/plan",
  expect.objectContaining({ method: "POST", body: JSON.stringify({ approved, change }) }),
];

describe("PlanCard", () => {
  it("marks a page the owner did not ask for, with the reason", () => {
    const [home] = RUN.plan!.pages;
    const pages = [home, { ...home, title: "Blog", route: "/blog", added: true, reason: "Visitors like news." }];
    setup({ ...RUN, plan: { ...RUN.plan!, pages } });
    expect(screen.getAllByText("Added by FORGE.")).toHaveLength(1);
    expect(screen.getByText(/Visitors like news/)).toBeInTheDocument();
  });

  it("shows the pages, the look and the first four checks", async () => {
    const { user } = setup(RUN);
    expect(screen.getByText("Welcome visitors")).toBeInTheDocument();
    expect(screen.getByText("#aa5500")).toBeInTheDocument();
    expect(screen.getByText(/Fraunces/)).toBeInTheDocument();
    expect(screen.queryByText("five")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show all 5 checks" }));
    expect(screen.getByText("five")).toBeInTheDocument();
  });

  it("shows what was taken from the website the owner gave", () => {
    const reference = { address: "https://example.com/", took: ["9 sections in the same order"], yours: ["The words"], features: ["Search"], unseen: [] };
    setup({ ...RUN, plan: { ...RUN.plan!, reference } });
    expect(screen.getByRole("heading", { name: "From the site you gave" })).toBeInTheDocument();
    expect(screen.getByText("https://example.com/")).toBeInTheDocument();
    expect(screen.getByText("9 sections in the same order")).toBeInTheDocument();
    expect(screen.queryByText("What FORGE could not see")).not.toBeInTheDocument();
  });

  it("approves the plan through the API and passes the updated build on", async () => {
    const { fetchMock, onRun, user } = setup(RUN);
    await user.click(screen.getByRole("button", { name: "Approve and build" }));
    expect(fetchMock).toHaveBeenCalledWith(...planCall(true, ""));
    await waitFor(() => expect(onRun).toHaveBeenCalledWith(expect.objectContaining({ id: "r1", status: "running" })));
  });

  it("needs text before a change can be sent", async () => {
    const { fetchMock, user } = setup(RUN);
    await user.click(screen.getByRole("button", { name: "Ask for a change" }));
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("What should change?"), "   ");
    expect(send).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("What should change?"), "Add a pricing page");
    await user.click(send);
    expect(fetchMock).toHaveBeenCalledWith(...planCall(false, "Add a pricing page"));
  });

  it("hides 'Ask for a change' when no change is left and offers to stop instead", () => {
    setup({ ...RUN, plan_changes_left: 0 });
    expect(screen.queryByRole("button", { name: "Ask for a change" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve and build" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop this build" })).toBeInTheDocument();
  });

  it("shows the API's message when the decision cannot be saved", async () => {
    const { user } = setup(RUN);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "This plan was already approved." }), { status: 409 })),
    );
    await user.click(screen.getByRole("button", { name: "Approve and build" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This plan was already approved.");
  });
});

describe("Go back to this version", () => {
  const built: Run = { ...RUN, status: "done", waiting: "", plan: null, version: "v1", summary: "A bakery page." };

  it("is offered only when the site can go back, and asks before it does", async () => {
    setup(built).unmount();
    expect(screen.queryByRole("button", { name: "Go back to this version" })).not.toBeInTheDocument();

    const next: Run = { ...built, id: "r2", kind: "restore", status: "queued" };
    const { fetchMock, onRun, user } = setup(built, next, true);
    await user.click(screen.getByRole("button", { name: "Go back to this version" }));
    expect(fetchMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Go back" }));
    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8000/api/runs/r1/restore",
      expect.objectContaining({ method: "POST" }),
    );
    await waitFor(() => expect(onRun).toHaveBeenCalledWith(next));
  });
});
