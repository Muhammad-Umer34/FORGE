import { describe, expect, it, vi } from "vitest";
import { api, ApiError, UNREACHABLE } from "@/lib/api";

function respond(status: number, body: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("api client", () => {
  it("sends the cookie and a JSON body", async () => {
    const fetchMock = respond(200, { id: "u1" });
    await api.login({ email: "a@b.co", password: "secret-pw" });
    expect(fetchMock).toHaveBeenCalledWith("http://localhost:8000/api/auth/login", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: "a@b.co", password: "secret-pw" }),
    });
  });

  it("shows the server's sentence when the detail is a string", async () => {
    respond(409, { detail: "A build is already in progress for this site." });
    await expect(api.startRun("p1", { message: "x", mode: "full", questions: false })).rejects.toThrow(
      "A build is already in progress for this site.",
    );
  });

  it("shows a plain sentence when the detail is a 422 list", async () => {
    respond(422, { detail: [{ loc: ["body", "email"], msg: "value is not a valid email" }] });
    const error = await api.login({ email: "nope", password: "x" }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("Please check what you typed.");
    expect(error.status).toBe(422);
  });

  it("says the builder is not reachable when the network call fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api.projects()).rejects.toThrow(UNREACHABLE);
  });

  it("goes to the sign-in page on 401, except on the sign-in pages themselves", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { pathname: "/", assign });
    respond(401, { detail: "Please sign in." });
    await expect(api.me()).rejects.toThrow("Please sign in.");
    expect(assign).toHaveBeenCalledWith("/login");

    assign.mockClear();
    vi.stubGlobal("location", { pathname: "/login", assign });
    respond(401, { detail: "Wrong email or password." });
    await expect(api.login({ email: "a@b.co", password: "wrong-pw" })).rejects.toThrow("Wrong email or password.");
    expect(assign).not.toHaveBeenCalled();
  });
});
