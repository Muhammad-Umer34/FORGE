import { Download } from "lucide-react";
import { api } from "@/lib/api";
import type { Project, Run, Tab } from "@/lib/types";
import { Button, LINK_BUTTON, LINK_BUTTON_PRIMARY } from "./ui";

/** The way to Supabase's approval page. The database card has the same one, with the details. */
export function ConnectSupabase({ project }: { project: Project }) {
  return (
    <a href={api.connectSupabaseUrl(project.id)} className={LINK_BUTTON_PRIMARY}>
      Connect Supabase
    </a>
  );
}

/** The buttons for what an answer named. The server picks them from a fixed list (`buttons` in lib/agents/guide.py). */
export function ChatButtons({ run, project, onOpen }: { run: Run; project: Project; onOpen: (tab: Tab) => void }) {
  // The account may have been connected since the answer was written.
  const connect = run.buttons.includes("connect_supabase") && Boolean(project.connect);
  const has = (button: Run["buttons"][number]) => run.buttons.includes(button);
  // Before connecting there is nothing else to do in Details.
  const details = has("open_details") && !connect;
  if (!connect && !details && !has("open_preview") && !has("open_code") && !has("download")) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {connect && <ConnectSupabase project={project} />}
      {details && <Button onClick={() => onOpen("details")}>Open Details</Button>}
      {has("open_preview") && <Button onClick={() => onOpen("preview")}>Open Preview</Button>}
      {has("open_code") && <Button onClick={() => onOpen("code")}>Open Code</Button>}
      {has("download") && (
        <a href={api.zipUrl(project.id)} className={LINK_BUTTON}>
          <Download aria-hidden className="size-4" /> Download zip
        </a>
      )}
    </div>
  );
}
