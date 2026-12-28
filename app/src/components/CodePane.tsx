"use client";

import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { ErrorNote, Loading } from "./ui";

const IMAGE = /\.(jpe?g|png|webp|gif)$/i;

/** Remount with a new `key` after each build so the list and the open file are fresh. */
export function CodePane({ projectId }: { projectId: string }) {
  const [files, setFiles] = useState<string[] | null>(null);
  const [path, setPath] = useState("");
  const [file, setFile] = useState<{ path: string; content: string } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    api
      .files(projectId)
      .then((list) => {
        if (!active) return;
        setFiles(list);
        setPath(list[0] ?? "");
      })
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [projectId]);

  useEffect(() => {
    if (!path || IMAGE.test(path)) return;
    let active = true;
    api
      .file(projectId, path)
      .then((result) => active && setFile(result))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [projectId, path]);

  const lines = file?.path === path ? file.content.split("\n") : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <p className="border-b border-line bg-white px-4 py-2.5 text-sm text-muted">
        This is the code of your site. Download the zip to run or edit it yourself.
      </p>
      {error && (
        <div className="p-4">
          <ErrorNote>{error} Open this tab again to retry.</ErrorNote>
        </div>
      )}
      {files === null ? (
        !error && (
          <div className="p-4">
            <Loading label="Loading the files..." />
          </div>
        )
      ) : (
        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <nav aria-label="Files" className="max-h-40 shrink-0 overflow-y-auto border-b border-line bg-white p-2 md:max-h-none md:w-56 md:border-r md:border-b-0">
            <ul>
              {files.map((name) => (
                <li key={name}>
                  <button
                    type="button"
                    aria-current={name === path}
                    onClick={() => {
                      setError("");
                      setPath(name);
                    }}
                    className={`w-full rounded-md px-2 py-1 text-left font-mono text-xs break-all ${
                      name === path ? "bg-ember-soft font-semibold text-ember-dark" : "hover:bg-paper"
                    }`}
                  >
                    {name}
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <div className="min-h-0 flex-1 overflow-auto bg-white" tabIndex={0} role="region" aria-label={`Code of ${path}`}>
            {files.length === 0 ? (
              <p className="p-4 text-muted">This site has no files yet.</p>
            ) : IMAGE.test(path) ? (
              // eslint-disable-next-line @next/next/no-img-element -- behind the sign-in cookie, which next/image does not send
              <img src={api.imageUrl(projectId, path)} alt={path} className="max-w-full p-4" />
            ) : lines === null ? (
              !error && (
                <div className="p-4">
                  <Loading label="Loading the file..." />
                </div>
              )
            ) : (
              <div className="flex w-max min-w-full font-mono text-xs leading-5">
                <pre aria-hidden className="sticky left-0 border-r border-line bg-paper px-3 py-3 text-right text-muted select-none">
                  {lines.map((_, index) => index + 1).join("\n")}
                </pre>
                <pre className="px-4 py-3">{file?.content}</pre>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
