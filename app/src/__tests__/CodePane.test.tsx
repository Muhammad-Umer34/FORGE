import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { CodePane } from "@/components/CodePane";

it("shows a photo as a picture and code as text", async () => {
  const fetchMock = vi.fn().mockImplementation(async (url: string) =>
    new Response(JSON.stringify(url.endsWith("/files") ? ["public/images/bread-1.jpg", "src/App.tsx"]
      : { path: "src/App.tsx", content: "export default 1" }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  render(<CodePane projectId="p1" />);
  expect(await screen.findByRole("img", { name: "public/images/bread-1.jpg" })).toHaveAttribute(
    "src", "http://localhost:8000/api/projects/p1/image?path=public%2Fimages%2Fbread-1.jpg");
  expect(fetchMock).toHaveBeenCalledTimes(1);
  await userEvent.click(screen.getByRole("button", { name: "src/App.tsx" }));
  expect(await screen.findByText("export default 1")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
});
