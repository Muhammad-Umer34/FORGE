import type { Activity, AdminLogin, CostRow, Health, NewRun, Project, Run, SiteDatabase, User } from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const UNREACHABLE = "The builder is not reachable. Check that it is running, then try again.";
const CHECK_INPUT = "Please check what you typed.";
const GENERIC = "Something went wrong. Please try again.";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : GENERIC;
}

function onSignInPage(): boolean {
  return ["/login", "/register", "/forgot", "/reset", "/confirm"].includes(window.location.pathname);
}

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(API_URL + path, {
      method,
      credentials: "include",
      ...(body === undefined
        ? {}
        : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
  } catch {
    throw new ApiError(UNREACHABLE, 0);
  }

  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }

  if (!response.ok) {
    if (response.status === 401 && !onSignInPage()) {
      // A full page load on purpose: it also throws away everything the signed-out person had on screen.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign("/login");
    }
    const detail = (data as { detail?: unknown } | null)?.detail;
    if (response.status === 422) throw new ApiError(CHECK_INPUT, 422);
    throw new ApiError(typeof detail === "string" && detail ? detail : GENERIC, response.status);
  }
  return data as T;
}

const enc = encodeURIComponent;

/** The secret part of a link from an email. It sits after "#", which browsers never send to a server. */
export function linkToken(): string {
  return window.location.hash.slice(1);
}

export const api = {
  health: () => request<Health>("/api/health"),
  register: (body: { email: string; name: string; password: string; invite: string }) =>
    request<User | { confirm_email: true }>("/api/auth/register", "POST", body),
  login: (body: { email: string; password: string }) => request<User>("/api/auth/login", "POST", body),
  resendConfirm: (email: string) => request<unknown>("/api/auth/resend", "POST", { email }),
  confirmEmail: (token: string) => request<unknown>("/api/auth/confirm", "POST", { token }),
  forgotPassword: (email: string) => request<unknown>("/api/auth/forgot", "POST", { email }),
  resetPassword: (token: string, password: string) => request<User>("/api/auth/reset", "POST", { token, password }),
  logout: () => request<unknown>("/api/auth/logout", "POST"),
  me: () => request<User>("/api/me"),

  projects: () => request<Project[]>("/api/projects"),
  createProject: (body: NewRun) => request<{ project: Project; run: Run }>("/api/projects", "POST", body),
  project: (id: string) => request<{ project: Project; runs: Run[] }>(`/api/projects/${enc(id)}`),
  renameProject: (id: string, name: string) => request<unknown>(`/api/projects/${enc(id)}`, "PATCH", { name }),
  deleteProject: (id: string) => request<unknown>(`/api/projects/${enc(id)}`, "DELETE"),
  startRun: (id: string, body: NewRun) => request<Run>(`/api/projects/${enc(id)}/runs`, "POST", body),
  files: (id: string) => request<string[]>(`/api/projects/${enc(id)}/files`),
  file: (id: string, path: string) =>
    request<{ path: string; content: string }>(`/api/projects/${enc(id)}/file?path=${enc(path)}`),
  imageUrl: (id: string, path: string) => `${API_URL}/api/projects/${enc(id)}/image?path=${enc(path)}`,
  zipUrl: (id: string) => `${API_URL}/api/projects/${enc(id)}/zip`,
  moveContent: (id: string) => request<Run>(`/api/projects/${enc(id)}/database/move`, "POST"),
  database: (id: string) => request<SiteDatabase>(`/api/projects/${enc(id)}/database`),
  pushDatabase: (id: string, approval: string, login?: AdminLogin) =>
    request<SiteDatabase>(`/api/projects/${enc(id)}/database/push`, "POST", { approval, ...login }),
  setAdminLogin: (id: string, login: AdminLogin) =>
    request<SiteDatabase>(`/api/projects/${enc(id)}/database/admin`, "POST", login),
  connectSupabaseUrl: (id: string) => `${API_URL}/api/supabase/connect?project_id=${enc(id)}`,
  disconnectSupabase: () => request<unknown>("/api/supabase/disconnect", "POST"),
  /** A link to the admin panel of the site's preview. It works once, for two minutes. */
  openAdmin: (id: string) => request<{ url: string }>(`/api/projects/${enc(id)}/admin`, "POST"),
  publish: (id: string) => request<{ published_url: string }>(`/api/projects/${enc(id)}/publish`, "POST"),

  run: (id: string) => request<Run>(`/api/runs/${enc(id)}`),
  sendAnswers: (id: string, answers: string[]) => request<Run>(`/api/runs/${enc(id)}/answers`, "POST", { answers }),
  decidePlan: (id: string, approved: boolean, change: string) =>
    request<Run>(`/api/runs/${enc(id)}/plan`, "POST", { approved, change }),
  cancelRun: (id: string) => request<Run>(`/api/runs/${enc(id)}/cancel`, "POST"),
  /** Puts the site back to how this request left it. Answers with the new entry for the conversation. */
  restoreRun: (id: string) => request<Run>(`/api/runs/${enc(id)}/restore`, "POST"),
  activity: (id: string) => request<{ run: Run; items: Activity[] }>(`/api/runs/${enc(id)}/activity?after=0`),
  streamUrl: (id: string, after: number) => `${API_URL}/api/runs/${enc(id)}/stream?after=${after}`,
  cost: (id: string) => request<CostRow[]>(`/api/runs/${enc(id)}/cost`),
  log: (id: string) => request<unknown>(`/api/runs/${enc(id)}/log`),
};
