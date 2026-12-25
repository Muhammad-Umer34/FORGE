import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { Activity, Run } from "./types";

type Handlers = {
  /** The last activity number already on screen, so the stream resumes after it. */
  lastSeq: () => number;
  onActivity: (item: Activity) => void;
  onRun: (run: Run) => void;
};

const RETRY_MS = 3000;

/**
 * Follows one build live while `live` is true. Reopens by itself after a lost
 * connection, always asking only for what is not on screen yet.
 * Returns true while it is trying to reconnect.
 */
export function useRunStream(runId: string, live: boolean, handlers: Handlers): boolean {
  const [reconnecting, setReconnecting] = useState(false);
  const latest = useRef(handlers);
  useEffect(() => {
    latest.current = handlers;
  });

  useEffect(() => {
    if (!live) return;
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;

    const open = () => {
      source = new EventSource(api.streamUrl(runId, latest.current.lastSeq()), { withCredentials: true });
      source.onopen = () => setReconnecting(false);
      source.addEventListener("activity", (event) => latest.current.onActivity(JSON.parse(event.data)));
      source.addEventListener("run", (event) => latest.current.onRun(JSON.parse(event.data)));
      source.addEventListener("end", () => {
        // The server closes after "end"; close here too so the browser does not reconnect.
        source?.close();
        // Fetch the final state once, in case the last "run" event was missed.
        api
          .run(runId)
          .then((run) => latest.current.onRun(run))
          .catch(() => {
            if (!stopped) retry();
          });
      });
      source.onerror = () => {
        source?.close();
        if (!stopped) retry();
      };
    };
    const retry = () => {
      setReconnecting(true);
      timer = setTimeout(open, RETRY_MS);
    };

    open();
    return () => {
      stopped = true;
      clearTimeout(timer);
      source?.close();
    };
  }, [runId, live]);

  return live && reconnecting;
}
