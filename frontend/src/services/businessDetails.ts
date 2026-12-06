// D:\FYP\FORGE-1\frontend\src\services\businessDetails.ts
// The owner's business details for their site (backend/routes/business_details.py, D-259, D-260).

import { apiBlob, apiFetch } from "./client";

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
