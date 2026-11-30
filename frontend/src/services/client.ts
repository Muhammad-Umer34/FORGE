// D:\FYP\FORGE-1\frontend\src\services\client.ts
// One place for every call to the FORGE backend (D-181).
// - Calls go to /api/* on this site; next.config.ts forwards them to FastAPI.
// - The access token lives only in this module's memory (never localStorage), so page scripts
//   injected by an attacker can't find it in storage. The refresh token is an HttpOnly cookie the
//   browser sends to /api/auth only.
// - If a call answers 401, the client refreshes once (shared by all callers and all tabs) and retries.

import { TokenResponse } from "@/types/auth";

/** An API failure with a message that is safe to show to the user. */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
  ) {
    super(message);
  }
}

const NETWORK_MESSAGE = "We couldn't reach FORGE. Check that the server is running, then try again.";

let accessToken: string | null = null;
let refreshing: Promise<TokenResponse | null> | null = null;
const signedOutListeners = new Set<() => void>();

export function setAccessToken(token: string | null) {
  accessToken = token;
}

/** Called when the session can't be renewed, so the app can show the sign-in page. */
export function onSignedOut(listener: () => void): () => void {
  signedOutListeners.add(listener);
  return () => signedOutListeners.delete(listener);
}

async function readError(response: Response): Promise<ApiError> {
  const body = await response.json().catch(() => ({}));
  const detail = body?.detail;
  if (typeof detail === "string") return new ApiError(response.status, detail);
  if (detail && typeof detail.message === "string") return new ApiError(response.status, detail.message, detail.code);
  if (typeof body?.message === "string") return new ApiError(response.status, body.message, body.field ?? undefined); // site data (D-250)
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") {
    return new ApiError(response.status, detail[0].msg.replace(/^Value error, /, ""), "invalid");
  }
  // A 5xx with no FORGE message: the studio could not reach the backend (examiner test R2).
  if (response.status >= 500) return new ApiError(response.status, NETWORK_MESSAGE, "unreachable");
  return new ApiError(response.status, `FORGE returned an error (${response.status}). Please try again.`);
}

async function send(path: string, init: RequestInit, withToken: boolean): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  if (withToken && accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  try {
    return await fetch(path, { ...init, headers, cache: "no-store", credentials: "same-origin" });
  } catch {
    throw new ApiError(0, NETWORK_MESSAGE);
  }
}

async function refreshOnce(): Promise<TokenResponse | null> {
  const attempt = async (): Promise<TokenResponse | null> => {
    for (let tries = 0; tries < 3; tries++) {
      const response = await send("/api/auth/refresh", { method: "POST" }, false);
      if (response.ok) return response.json();
      // 409: another tab renewed the session a moment ago; the browser now has its new cookie.
      if (response.status === 409) {
        await new Promise((resolve) => setTimeout(resolve, 250 * (tries + 1)));
        continue;
      }
      if (response.status === 401) return null;
      throw await readError(response);
    }
    return null;
  };
  // Tabs take turns, so two tabs never spend the same refresh token at once.
  const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
  return locks ? locks.request("forge-refresh", attempt) : attempt();
}

/** Renew the session from the refresh cookie. Resolves to null when the user is signed out. */
export function refreshSession(): Promise<TokenResponse | null> {
  if (!refreshing) {
    refreshing = refreshOnce()
      .then((result) => {
        setAccessToken(result?.access_token ?? null);
        return result;
      })
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

/** Follow a server-sent event stream (signed in; EventSource cannot send the token header). Resolves at "end". */
export async function apiEvents(path: string, onData: (data: Record<string, unknown>) => void): Promise<void> {
  let response = await send(path, {}, true);
  if (response.status === 401 && (await refreshSession())) response = await send(path, {}, true);
  if (!response.ok || !response.body) throw await readError(response);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      if (block.startsWith("event: end")) return;
      const line = block.split("\n").find((l) => l.startsWith("data: "));
      if (line) onData(JSON.parse(line.slice(6)));
    }
  }
}

/** A signed-in file from the backend as a Blob (the owner's uploaded pictures, D-259): an <img> cannot send the token. */
export async function apiBlob(path: string): Promise<Blob> {
  let response = await send(path, {}, true);
  if (response.status === 401 && (await refreshSession())) response = await send(path, {}, true);
  if (!response.ok) throw await readError(response);
  return response.blob();
}

/** A call to the backend. Signed-in calls retry once after renewing an expired access token. */
export async function apiFetch<T>(path: string, init: RequestInit = {}, { auth = true } = {}): Promise<T> {
  let response = await send(path, init, auth);
  if (auth && response.status === 401) {
    const renewed = await refreshSession();
    if (!renewed) {
      signedOutListeners.forEach((listener) => listener());
      throw new ApiError(401, "Please sign in again.", "signed_out");
    }
    response = await send(path, init, true);
  }
  if (!response.ok) throw await readError(response);
  return (response.status === 204 ? undefined : await response.json()) as T;
}
