"use client";

import { ExternalLink, RotateCw } from "lucide-react";
import { useState } from "react";
import { Segmented } from "./ui";

const DEVICES = [
  { value: "desktop", label: "Desktop" },
  { value: "tablet", label: "Tablet" },
  { value: "phone", label: "Phone" },
] as const;

const WIDTHS = { desktop: "100%", tablet: "768px", phone: "390px" };
const TOOL = "inline-flex items-center gap-1.5 rounded-lg border border-line bg-white px-3 py-1.5 text-sm font-medium hover:bg-paper";

export function PreviewPane({
  previewUrl,
  version,
  building,
}: {
  previewUrl: string;
  /** Changes whenever a build finishes, so the preview shows the newest site. */
  version: string;
  building: boolean;
}) {
  const [device, setDevice] = useState<keyof typeof WIDTHS>("desktop");
  const [reloads, setReloads] = useState(0);

  if (!previewUrl) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-6 p-8">
        <div aria-hidden className="card flex w-full max-w-md animate-pulse flex-col gap-3 p-5">
          <div className="h-4 w-1/3 rounded bg-line" />
          <div className="h-24 rounded bg-line/70" />
          <div className="h-3 w-5/6 rounded bg-line" />
          <div className="h-3 w-2/3 rounded bg-line" />
        </div>
        <div className="max-w-md text-center">
          <h2 className="font-semibold">Your preview will appear here</h2>
          <p className="mt-1 text-muted">
            {building
              ? "It shows up by itself when the first build finishes. A full build takes about 2 to 4 minutes, a quick build about 1 minute."
              : "It shows up when the first build finishes successfully. Use the conversation to try the build again."}
          </p>
        </div>
      </div>
    );
  }

  const separator = previewUrl.includes("?") ? "&" : "?";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line bg-white px-4 py-2">
        <Segmented label="Preview size" options={[...DEVICES]} value={device} onChange={setDevice} className="mr-auto" />
        <button type="button" onClick={() => setReloads(reloads + 1)} className={TOOL}>
          <RotateCw aria-hidden className="size-4" /> Reload
        </button>
        <a href={previewUrl} target="_blank" rel="noreferrer" className={TOOL}>
          <ExternalLink aria-hidden className="size-4" /> Open in new tab
        </a>
      </div>
      <div className="flex min-h-0 flex-1 justify-center overflow-auto p-4">
        <iframe
          key={`${version}-${reloads}`}
          src={`${previewUrl}${separator}v=${encodeURIComponent(version)}`}
          title="Preview of your site"
          style={{ width: WIDTHS[device] }}
          className="h-full min-h-96 max-w-full shrink-0 rounded-xl border border-line bg-white shadow-card"
        />
      </div>
    </div>
  );
}
