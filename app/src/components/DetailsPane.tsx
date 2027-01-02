"use client";

import { Download } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { money, roleName } from "@/lib/format";
import type { CostRow, Run } from "@/lib/types";
import { DatabaseCard } from "./DatabaseCard";
import { Button, ErrorNote, Loading } from "./ui";

/** Cost of the newest finished request. Remount with a new `key` when that request changes. */
export function DetailsPane({ run, onRun }: { run: Run | undefined; onRun: (run: Run) => void }) {
  const [rows, setRows] = useState<CostRow[] | null>(null);
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const runId = run?.id;

  useEffect(() => {
    if (!runId) return;
    let active = true;
    api
      .cost(runId)
      .then((result) => active && setRows(result))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [runId]);

  async function downloadLog(id: string) {
    setDownloading(true);
    setError("");
    try {
      // Fetched with the sign-in cookie, then saved from memory: a plain link would only open the file.
      const blob = new Blob([JSON.stringify(await api.log(id), null, 2)], { type: "application/json" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `forge-log-${id}.json`;
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setDownloading(false);
    }
  }

  if (!run) {
    return <p className="p-8 text-center text-muted">Details appear here when the first build finishes.</p>;
  }

  const total = (pick: (row: CostRow) => number) => (rows ?? []).reduce((sum, row) => sum + pick(row), 0);
  const tokens = (row: CostRow) => row.input_tokens + row.output_tokens;

  return (
    <div className="relative flex flex-col gap-4 overflow-y-auto p-4 [&>*]:shrink-0">
      <DatabaseCard projectId={run.project_id} onRun={onRun} />

      <div>
        <h2 className="font-semibold">What the latest request used</h2>
        <p className="hint">
          For: &quot;{run.message.length > 120 ? `${run.message.slice(0, 120)}...` : run.message}&quot;
        </p>
      </div>

      <ErrorNote>{error}</ErrorNote>

      {rows === null ? (
        !error && <Loading label="Loading the details..." />
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Cost of the latest request, by step</caption>
            <thead className="border-b border-line text-muted">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-medium">Step</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium" title="How many times an AI model was asked for help.">AI requests</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium" title="Tokens are the pieces of text an AI model reads and writes.">Tokens</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium">Cost</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.role} className="border-b border-line">
                  <th scope="row" className="px-4 py-2.5 font-normal">{roleName(row.role)}</th>
                  <td className="px-4 py-2.5 text-right">{row.requests}</td>
                  <td className="px-4 py-2.5 text-right">{tokens(row).toLocaleString()}</td>
                  <td className="px-4 py-2.5 text-right">{money(row.cost_usd)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot className="font-semibold">
              <tr>
                <th scope="row" className="px-4 py-2.5">Total</th>
                <td className="px-4 py-2.5 text-right">{total((row) => row.requests)}</td>
                <td className="px-4 py-2.5 text-right">{total(tokens).toLocaleString()}</td>
                <td className="px-4 py-2.5 text-right">{money(total((row) => row.cost_usd))}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}

      <div>
        <Button onClick={() => downloadLog(run.id)} busy={downloading}>
          {!downloading && <Download aria-hidden className="size-4" />} Download full log
        </Button>
        <p className="hint mt-1.5">A file with every step the team took. Useful if you need to report a problem.</p>
      </div>
    </div>
  );
}
