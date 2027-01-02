"use client";

import { useState } from "react";
import type { Project } from "@/lib/types";
import { OpenAdmin } from "./ChatButtons";
import { LINK_BUTTON, Button, Segmented } from "./ui";

const DEVICES = [
  { value: "desktop", label: "Desktop" },
  { value: "tablet", label: "Tablet" },
  { value: "phone", label: "Phone" },
] as const;

const WIDTHS = { desktop: "100%", tablet: "768px", phone: "390px" };

export function PreviewPane({
  project,
  version,
}: {
  project: Project;
  /** Changes whenever a build finishes, so the preview shows the newest site. */
  version: string;
}) {
  const [device, setDevice] = useState<keyof typeof WIDTHS>("desktop");
  const [reloads, setReloads] = useState(0);
  const previewUrl = project.preview_url;

  const separator = previewUrl.includes("?") ? "&" : "?";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2.5 px-5 pt-3">
        <Segmented label="Preview size" options={[...DEVICES]} value={device} onChange={setDevice} />
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setReloads(reloads + 1)}>Reload</Button>
          {project.admin && <OpenAdmin project={project} />}
          <a href={previewUrl} target="_blank" rel="noreferrer" className={LINK_BUTTON}>
            Open in new tab
          </a>
        </div>
      </div>
      <div className="flex min-h-0 flex-1 justify-center overflow-auto px-5 pt-3.5 pb-5">
        <iframe
          key={`${version}-${reloads}`}
          src={`${previewUrl}${separator}v=${encodeURIComponent(version)}`}
          title="Preview of your site"
          style={{ width: WIDTHS[device] }}
          className="h-full min-h-[70dvh] max-w-full shrink-0 rounded-[10px] border border-line bg-white lg:min-h-0"
        />
      </div>
    </div>
  );
}
