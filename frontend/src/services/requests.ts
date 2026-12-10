// D:\FYP\FORGE-1\frontend\src\services\requests.ts
// Website-request API (backend/routes/requests.py). Every request belongs to a project (D-179).

import { ConfirmationDecision, ImageColours, PlanDecision, RequestEnvelope } from "@/types/request";
import { apiEvents, apiFetch } from "./client";

const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/requests`;
const one = (projectId: string, requestId: string) => `${base(projectId)}/${encodeURIComponent(requestId)}`;

export function createRequest(projectId: string, prompt: string): Promise<RequestEnvelope> {
  return apiFetch(base(projectId), { method: "POST", body: JSON.stringify({ prompt }) });
}

export function getRequest(projectId: string, requestId: string): Promise<RequestEnvelope> {
  return apiFetch(one(projectId, requestId));
}

/** The owner's next message in the clarification chat: typed text, or the text of a quick reply (D-316). */
export function sendMessage(projectId: string, requestId: string, text: string): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/message`, { method: "POST", body: JSON.stringify({ text }) });
}

export function confirmBrief(projectId: string, requestId: string, decision: ConfirmationDecision): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/confirmation`, { method: "POST", body: JSON.stringify(decision) });
}

/** Approve the plan, ask for one change, or cancel it. */
export function decidePlan(projectId: string, requestId: string, decision: PlanDecision): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/plan`, { method: "POST", body: JSON.stringify(decision) });
}

/** Try a failed build again from the saved plan (D-298). */
export function retryBuild(projectId: string, requestId: string): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/retry-build`, { method: "POST" });
}

/** Plan the site again from the summary the owner confirmed; the chat is kept (D-327). */
export function retryPlan(projectId: string, requestId: string): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/retry-plan`, { method: "POST" });
}

/** Continue a paused request from its last saved step. */
export function resumeRequest(projectId: string, requestId: string): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/resume`, { method: "POST" });
}

/** End a paused request for good. */
export function cancelRequest(projectId: string, requestId: string): Promise<RequestEnvelope> {
  return apiFetch(`${one(projectId, requestId)}/cancel`, { method: "POST" });
}

/** Upload a logo or website screenshot; our backend returns its main colours (no model call, not stored). */
export function readImageColours(projectId: string, requestId: string, kind: "logo" | "screenshot", file: File): Promise<ImageColours> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch(`${one(projectId, requestId)}/image?kind=${kind}`, { method: "POST", body: form });
}

/** Follow a running step's progress lines (the build, D-233) until it ends. */
/** One progress event of a running build (D-233, D-240). `input`: what the frontend agent received; `url`: the live
 * preview; `file`: a page just written. */
export type BuildEvent = {
  agent?: "database" | "backend" | "integration";   // the frontend's lines carry `stage` instead
  stage?: string;
  message?: string;
  stream?: string;                                  // a chat reply as far as it has been written (D-331)
  url?: string;
  file?: string;
  input?: FrontendInput;
  // shared contract 6.3: one progress shape for every stage, sent once the backend reports real steps
  type?: "progress" | "result";                    // "result": the end of a background "Update my site" (D-470)
  step?: string;
  label?: string;
  done?: number;
  total?: number;
};

/** A real progress step from the backend (shared contract 6.3), or null for any other event. */
export function progressOf(event: BuildEvent): { label: string; done?: number; total?: number } | null {
  if (event.type !== "progress" || !event.label) return null;
  return { label: event.label, done: event.done, total: event.total };
}

export type FrontendInput = {
  business_type?: string | null;
  pages: { title: string; route: string; sections: { section: string; component: string; variant?: string | null }[] }[];
  site_wide: string[];
  direction: Record<string, string>;
  theme: { fonts?: { heading?: string; body?: string } | null; primary?: string | null; mode?: string };
  texts: number;
  content_fields: number;
};

/** Whether a built site's live preview still runs (D-470). "too_many_previews": FORGE put it to sleep for a newer
 *  one; "not_running": never started on this server, or the server restarted. */
export interface PreviewStatus {
  running: boolean;
  url: string | null;
  stopped?: "too_many_previews" | "not_running";
}

export function previewStatus(projectId: string, requestId: string): Promise<PreviewStatus> {
  return apiFetch(`${one(projectId, requestId)}/preview`);
}

/** Start the live preview of a built site again from its saved files (after a reload or a server restart). */
export function startPreview(projectId: string, requestId: string): Promise<{ url: string }> {
  return apiFetch(`${one(projectId, requestId)}/preview`, { method: "POST" });
}

export function followRun(projectId: string, requestId: string, onEvent: (event: BuildEvent) => void): Promise<void> {
  return apiEvents(`${one(projectId, requestId)}/events`, (data) => onEvent(data as BuildEvent));
}

// A step the backend runs in the background (FORGE_ASYNC_STEPS, D-404) answers with one of these at once.
const WORKING = ["processing", "planning"];

/** A background step (D-404, D-470): follow its progress until the run ends, then read where the request stands.
 *  A stream that cannot be read is not an error: the request is read anyway. After `rounds` rounds a run still
 *  working is returned as it is (the studio then shows "Check again"). Also used after a reload. */
export async function settleRun(projectId: string, first: RequestEnvelope,
                                onStep: (step: NonNullable<ReturnType<typeof progressOf>>) => void, rounds = 3): Promise<RequestEnvelope> {
  let next = first;
  for (let round = 0; round < rounds && WORKING.includes(next.status); round += 1) {
    try {
      await followRun(projectId, next.request_id, (event) => {
        const step = progressOf(event);
        if (step) onStep(step);
      });
    } catch {
      /* read the request below */
    }
    next = await getRequest(projectId, next.request_id);
  }
  return next;
}
