// D:\FYP\FORGE-1\frontend\src\services\businessDetails.ts
// The owner's business details for their site (backend/routes/business_details.py, D-259, D-260).

import { ApiError, apiBlob, apiFetch } from "./client";
import { followRun, progressOf } from "./requests";

export type Widget =
  | "text" | "long_text" | "number" | "money" | "date" | "time" | "datetime" | "email" | "phone" | "url"
  | "boolean" | "choice" | "image" | "list" | "social" | "hours";

export interface ItemField {
  name: string;
  label: string;
  widget: Widget;
  required: boolean;
}

export interface DetailField {
  key: string;
  label: string;
  widget: Widget;
  required: boolean;
  items: ItemField[];
  hint: string | number | null;
  networks: string[] | null;
  network_names?: Record<string, string> | null;   // shown names from components/social_networks.json
}

export interface DetailGroup {
  id: string;
  title: string;
  fields: DetailField[];
}

export interface DetailImage {
  id: string;
  key: string;
  filename: string;
  mime: string;
  size: number;
}

export type Values = Record<string, unknown>;

/** A list the site keeps on the Site data page (D-268), with the columns a quick add asks for. */
export interface SiteList {
  table: string;
  label: string;
  rows: number | null;
  columns: { name: string; label: string; type: string; required: boolean; options: string[] }[];
}

export interface DetailsForm {
  groups: DetailGroup[];
  values: Values;
  images: DetailImage[];
  required_filled: number;
  required_total: number;
  site_lists: SiteList[];
  site_data_names: string[];
}

export interface ApplyResult {
  ok?: boolean;
  status?: "processing";      // FORGE_ASYNC_STEPS: the work goes on in the background; follow the request's events
  request_id?: string;
  message?: string;
  steps: string[];
  checks: number;
  built: boolean | null;
  required_filled: number;
  required_total: number;
  sample_banner: boolean;
}

const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/details`;

export function getDetails(projectId: string): Promise<DetailsForm> {
  return apiFetch(base(projectId));
}

export function saveDetails(projectId: string, values: Values): Promise<{ required_filled: number; required_total: number }> {
  return apiFetch(base(projectId), { method: "PUT", body: JSON.stringify({ values }) });
}

export function uploadImage(projectId: string, key: string, file: File): Promise<DetailImage> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch(`${base(projectId)}/images?key=${encodeURIComponent(key)}`, { method: "POST", body });
}

export function deleteImage(projectId: string, id: string): Promise<void> {
  return apiFetch(`${base(projectId)}/images/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function imageBlob(projectId: string, id: string): Promise<Blob> {
  return apiBlob(`${base(projectId)}/images/${encodeURIComponent(id)}`);
}

export function applyDetails(projectId: string): Promise<ApplyResult> {
  return apiFetch(`${base(projectId)}/apply`, { method: "POST" });
}

/** "Update my site" to the end (D-470). With FORGE_ASYNC_STEPS the call answers at once with status "processing";
 *  each step then comes as a progress event of the request and the last event is the result. Without it the call
 *  itself answers with the result. A failed update is thrown as an ApiError with the backend's message. */
export async function applyAndFollow(projectId: string, onStep: (label: string) => void): Promise<ApplyResult> {
  const started = await applyDetails(projectId);
  if (started.status !== "processing" || !started.request_id) return started;
  let result: ApplyResult | null = null;
  const steps: string[] = [];
  await followRun(projectId, started.request_id, (event) => {
    const step = progressOf(event);
    if (event.type === "result") result = event as unknown as ApplyResult;
    else if (step) {
      steps.push(step.label);
      onStep(step.label);
    }
  });
  const end = result as ApplyResult | null;
  if (!end) throw new ApiError(0, "FORGE lost track of the update. Open your site to see whether it changed, or try again.");
  if (end.ok === false) throw new ApiError(500, end.message ?? "Your details could not be put into the site.");
  return { ...end, steps: end.steps?.length ? end.steps : steps };
}
