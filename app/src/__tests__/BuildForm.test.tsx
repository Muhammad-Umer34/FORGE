import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { BuildForm } from "@/components/BuildForm";

it("asks for a description, starts the build, and is ready for the next one", async () => {
  const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ project: { id: "p1" }, run: {} }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  const onCreated = vi.fn();
  const user = userEvent.setup();
  render(<BuildForm buildsLeft={3} quickBuild={false} links blocked={false} onCreated={onCreated} />);
  await user.click(screen.getByRole("button", { name: "Start" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Describe your site first");
  expect(fetchMock).not.toHaveBeenCalled();

  await user.click(screen.getByRole("button", { name: "Portfolio" }));
  await user.click(screen.getByRole("button", { name: "Start" }));
  await waitFor(() => expect(onCreated).toHaveBeenCalledWith("p1"));
  // Next keeps the page mounted while the person is away.
  expect(screen.getByRole("button", { name: "Start" })).toBeEnabled();
  expect(screen.getByLabelText("Describe it in your own words")).toHaveValue("");
});

it("sends the website to follow as a line of the message, also with nothing else written", async () => {
  const fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ project: { id: "p1" }, run: {} }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  const user = userEvent.setup();
  render(<BuildForm buildsLeft={3} quickBuild={false} links blocked={false} onCreated={vi.fn()} />);
  await user.type(screen.getByLabelText(/Website to follow/), "www.example.com");
  await user.click(screen.getByRole("button", { name: "Start" }));
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  expect(JSON.parse(fetchMock.mock.calls[0][1].body).message).toBe("Website to follow: www.example.com");
});

it("has no such field when the server switched it off", () => {
  render(<BuildForm buildsLeft={3} quickBuild={false} links={false} blocked={false} onCreated={vi.fn()} />);
  expect(screen.queryByLabelText(/Website to follow/)).not.toBeInTheDocument();
});
