import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Studio } from "@/components/Studio";
import type { Run } from "@/lib/types";
import cases from "./guide.json";

// The chat explains this page from lib/agents/guide.py. guide.json is what that guide says about each case; it is written by
// `python test/test_guide.py`. When a test fails, the page and the guide disagree about who sees a button: correct the one that is wrong.

vi.mock("next/navigation", () => ({ useParams: () => ({ id: "p1" }) }));

const RUN: Run = {
  id: "r1", project_id: "p1", message: "A bakery site", status: "done", waiting: "", mode: "full", kind: "new_site", version: "v1",
  queue_position: 0, questions: [], plan: null, plan_changes_left: 1, buttons: [], summary: "One page.", failure: "",
  result: { tests_passed: 9, tests_total: 9, look_score: 4, qa_rounds: 1, accessibility_serious: 0 },
  requests: 0, tokens: 0, cost_usd: 0, seconds: 60, created_at: "", finished_at: "",
};
const BUILT: Run[] = [RUN, { ...RUN, id: "r2", kind: "edit", version: "v2", message: "Green button", result: null }];
const ASKED: Run[] = [{ ...RUN, status: "answered", kind: "question", version: "", result: null }];

/** The names of everything on the screen now that can be pressed or filled in, and of the results. */
function names(): string[] {
  return [...document.querySelectorAll("button, a, summary, label, dt")]
    .filter((part) => !part.closest("dialog:not([open]), [hidden]"))
    .map((part) => part.textContent!.trim());
}

describe("the guide and the site's page", () => {
  beforeEach(() => {
    vi.stubGlobal("EventSource", class { addEventListener() {} close() {} });
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
  });

  it.each(cases)("agree: $name", async ({ project, team, database, shown, hidden }) => {
    const runs = project.built ? BUILT : ASKED;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async (url: string) => {
      const path = new URL(url).pathname;
      const body = path === "/api/me" ? { can_publish: team, is_team: team }
        : path === "/api/projects/p1" ? { runs, project: { ...project, preview_url: "http://p-p1.localhost:8100", admin: database.admin,
          connect: !database.has_database || !database.supabase.available || database.supabase.linked ? "" : database.connected ? "again" : "first" } }
        : path.endsWith("/activity") ? { run: runs.find((run) => path.includes(run.id)), items: [] }
        : path.endsWith("/database") ? database
        : [];
      return new Response(JSON.stringify(body), { status: 200 });
    }));
    render(<Studio />);
    const user = userEvent.setup();
    await screen.findByRole("link", { name: "All sites" });
    const seen = new Set(names());
    const press = async (name: string) => {
      const button = screen.queryByRole("button", { name });
      if (!button) return;
      await user.click(button);
      names().forEach((found) => seen.add(found));
    };
    // Everything that one press can bring up. A question is closed again before the next press.
    const questions = [["Go back to this version", "Keep the site as it is"], ["Put the database live", "Not now"], ["Connect the site", "Not now"],
      ["Use the team's project instead", "Not now"], ["Create your admin login", "Not now"], ["Set a new admin login", "Not now"],
      ["Disconnect Supabase", "Stay connected"]];
    await press("Code");
    await press("Details");
    if (project.built) {
      await screen.findByRole("button", { name: "Download full log" });
      if (database.has_database) await waitFor(() => expect(screen.getByText("This site saves data")).toBeInTheDocument());
      names().forEach((found) => seen.add(found));
    }
    for (const [open, close] of questions) {
      await press(open);
      await press(close);
    }
    await press("Hide chat");

    expect(shown.filter((name) => !seen.has(name)), "the guide says these are on the screen").toEqual([]);
    expect(hidden.filter((name) => seen.has(name)), "the guide says these are not on the screen").toEqual([]);
  });
});
