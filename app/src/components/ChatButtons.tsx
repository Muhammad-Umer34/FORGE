import { Download } from "lucide-react";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import type { Project, Run, Tab } from "@/lib/types";
import { Button, ErrorNote, LINK_BUTTON, LINK_BUTTON_PRIMARY } from "./ui";

/** The way to Supabase's approval page. The database card has the same one, with the details. */
export function ConnectSupabase({ project }: { project: Project }) {
  return (
    <a href={api.connectSupabaseUrl(project.id)} className={LINK_BUTTON_PRIMARY}>
      Connect Supabase
    </a>
  );
}

/** The preview's admin page in a new tab, signed in. */
export function OpenAdmin({ project }: { project: Project }) {
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");

  async function openAdmin() {
    // Opened before the answer is here: a browser blocks a new tab that comes later than the click.
    const tab = window.open("", "_blank");
    if (!tab) return setError("Your browser blocked the new tab. Allow pop-ups for FORGE, then try again.");
    setOpening(true);
    setError("");
    try {
      const { url } = await api.openAdmin(project.id);
      tab.opener = null;
      tab.location.replace(url);
    } catch (e) {
      tab.close();
      setError(errorText(e));
    } finally {
      setOpening(false);
    }
  }

  return (
    <>
      <Button onClick={openAdmin} busy={opening}>
        Open admin panel
      </Button>
      {error && (
        <div className="basis-full">
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
    </>
  );
}

/** The buttons for what an answer named. The server picks them from a fixed list (`buttons` in lib/agents/guide.py). */
export function ChatButtons({ run, project, onOpen }: { run: Run; project: Project; onOpen: (tab: Tab) => void }) {
  // The account may have been connected since the answer was written.
  const connect = run.buttons.includes("connect_supabase") && Boolean(project.connect);
  const has = (button: Run["buttons"][number]) => run.buttons.includes(button);
  // Before connecting there is nothing else to do in Details.
  const details = has("open_details") && !connect;
  const admin = has("open_admin") && project.admin;
  if (!connect && !details && !admin && !has("open_preview") && !has("open_code") && !has("download")) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {connect && <ConnectSupabase project={project} />}
      {details && <Button onClick={() => onOpen("details")}>Open Details</Button>}
      {admin && <OpenAdmin project={project} />}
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
