import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthForm } from "@/components/AuthForm";
import { ConfirmEmail } from "@/components/ConfirmEmail";
import { ResetForm } from "@/components/ResetForm";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

/** Each address answers with its [status, body]. */
function answer(routes: Record<string, [number, unknown]>) {
  const fetchMock = vi.fn().mockImplementation(async (url: string) => {
    const [status, body] = routes[url.replace("http://localhost:8000/api", "")] ?? [200, { ok: true }];
    return new Response(JSON.stringify(body), { status });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
const sent = (path: string, body: unknown) => [
  `http://localhost:8000/api${path}`,
  expect.objectContaining({ method: "POST", body: JSON.stringify(body) }),
];

async function signIn() {
  const user = userEvent.setup();
  render(<AuthForm mode="login" />);
  await user.type(screen.getByLabelText("Email"), "sara@example.com");
  await user.type(screen.getByLabelText("Password"), "long-enough");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  return user;
}

describe("account screens", () => {
  beforeEach(() => {
    replace.mockClear();
    window.location.hash = "";
  });

  it("offers a reset when the account is locked, with the address already filled in", async () => {
    const fetchMock = answer({ "/auth/login": [423, { detail: "Too many wrong passwords." }] });
    const user = await signIn();
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 15 minutes");
    await user.click(screen.getByRole("button", { name: "Reset my password" }));
    expect(await screen.findByRole("heading", { name: "Check your email" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(...sent("/auth/forgot", { email: "sara@example.com" }));
  });

  it("asks an unconfirmed account to open its email, and can send the link again", async () => {
    const fetchMock = answer({ "/auth/login": [403, { detail: "Confirm your email address first." }] });
    const user = await signIn();
    expect(await screen.findByRole("heading", { name: "Check your email" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send the link again" }));
    expect(fetchMock).toHaveBeenCalledWith(...sent("/auth/resend", { email: "sara@example.com" }));
    expect(replace).not.toHaveBeenCalled();
  });

  it("goes home after registering only when no confirmation is needed", async () => {
    for (const [made, home] of [[{ confirm_email: true }, 0], [{ id: "u1" }, 1]] as const) {
      answer({ "/auth/register": [200, made], "/health": [200, { email_ready: home === 0 }] });
      const user = userEvent.setup();
      const view = render(<AuthForm mode="register" />);
      await user.type(screen.getByLabelText("Your name"), "Sara");
      await user.type(screen.getByLabelText("Email"), "sara@example.com");
      await user.type(screen.getByLabelText("Password"), "long-enough");
      await user.click(screen.getByRole("button", { name: "Create account" }));
      expect(replace).toHaveBeenCalledTimes(home);
      expect(screen.queryAllByRole("heading", { name: "Check your email" })).toHaveLength(1 - home);
      view.unmount();
    }
  });

  it("sends the new password with the link's token, but not when the two differ", async () => {
    const fetchMock = answer({});
    window.location.hash = "#secret-token";
    const user = userEvent.setup();
    render(<ResetForm />);
    await user.type(screen.getByLabelText("New password"), "another-one");
    await user.type(screen.getByLabelText("Repeat new password"), "another-two");
    await user.click(screen.getByRole("button", { name: "Save and sign in" }));
    expect(screen.getByRole("alert")).toHaveTextContent("not the same");
    expect(fetchMock).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("Repeat new password"));
    await user.type(screen.getByLabelText("Repeat new password"), "another-one");
    await user.click(screen.getByRole("button", { name: "Save and sign in" }));
    expect(fetchMock).toHaveBeenCalledWith(...sent("/auth/reset", { token: "secret-token", password: "another-one" }));
    expect(replace).toHaveBeenCalledWith("/");
  });

  it("uses the confirmation link only when the button is pressed", async () => {
    const fetchMock = answer({});
    window.location.hash = "#secret-token";
    render(<ConfirmEmail />);
    expect(fetchMock).not.toHaveBeenCalled();
    await userEvent.setup().click(screen.getByRole("button", { name: "Confirm my email" }));
    expect(fetchMock).toHaveBeenCalledWith(...sent("/auth/confirm", { token: "secret-token" }));
    expect(await screen.findByRole("heading", { name: "Your email is confirmed" })).toBeInTheDocument();
  });
});
