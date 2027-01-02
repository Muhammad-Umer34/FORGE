"use client";

import { Database } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { api, errorText } from "@/lib/api";
import { plural } from "@/lib/format";
import type { AdminLogin, Run, SiteDatabase } from "@/lib/types";
import { Field } from "./AuthCard";
import { Button, ConfirmDialog, ErrorNote, LINK_BUTTON_PRIMARY } from "./ui";

const CAME_BACK: Record<string, string> = {
  refused: "Supabase was not connected, because the request was not approved.",
  failed: "Supabase could not be connected. Please try again.",
};

/** The email and password the owner will open the live admin page with. They are sent on and kept nowhere in the studio. */
function LoginForm({ onSave }: { onSave: (login: AdminLogin) => void }) {
  const [error, setError] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const typed = new FormData(event.currentTarget);
    const password = String(typed.get("password"));
    if (password !== typed.get("again")) return setError("The two passwords are not the same.");
    onSave({ email: String(typed.get("email")).trim(), password });
  }

  return (
    <form id="admin-login" onSubmit={submit} className="mt-4 flex flex-col gap-3 text-ink">
      <Field label="Email for the admin panel" name="email" type="email" maxLength={254} autoComplete="email" />
      <Field
        label="Password for the admin panel"
        hint="8 to 72 characters. FORGE does not keep it."
        name="password"
        type="password"
        minLength={8}
        maxLength={72}
        autoComplete="new-password"
      />
      <Field label="Repeat that password" name="again" type="password" autoComplete="new-password" />
      <ErrorNote>{error}</ErrorNote>
    </form>
  );
}

/**
 * Shown only for a site that saves data. Everyone sees who can reach the data, in plain words.
 * The owner connects their own Supabase account, reads the SQL and approves it. A team member who has not connected
 * one can use the team's shared project.
 */
export function DatabaseCard({ projectId, onRun }: { projectId: string; onRun: (run: Run) => void }) {
  const [data, setData] = useState<SiteDatabase | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<"" | "live" | "login" | "disconnect">("");
  const [justDone, setJustDone] = useState(false);

  useEffect(() => {
    let active = true;
    // The answer Supabase's page sent back is shown once: a reload must not repeat it.
    const back = new URLSearchParams(window.location.search).get("supabase");
    if (back) {
      window.history.replaceState(null, "", window.location.pathname);
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setError(CAME_BACK[back] ?? "");
    }
    api
      .database(projectId)
      .then((result) => active && setData(result))
      .catch((e) => active && setError(errorText(e)));
    return () => {
      active = false;
    };
  }, [projectId]);

  async function run(action: () => Promise<SiteDatabase>, done: boolean) {
    setConfirm("");
    setBusy(true);
    setError("");
    setJustDone(false);
    try {
      const result = await action();
      setData(result);
      setError(result.login_problem ?? "");
      setJustDone(done);
    } catch (e) {
      setError(errorText(e));
      // Some changes may be live already, or the connection may have ended: show how things stand now.
      await api.database(projectId).then(setData, () => {});
    } finally {
      setBusy(false);
    }
  }

  async function moveContent() {
    setBusy(true);
    setError("");
    try {
      onRun(await api.moveContent(projectId));
      setData((old) => old && { ...old, can_move: false });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!data?.has_database) return <ErrorNote>{error}</ErrorNote>;
  const waiting = data.pending.length;
  const { available, linked, dashboard } = data.supabase;
  const moving = Object.entries(data.sql.find((change) => change.rows)?.rows ?? {});
  const needsLogin = data.login === "needed";
  const goLive = (login?: AdminLogin) => run(() => api.pushDatabase(projectId, data.approval, login), true);

  return (
    <section aria-labelledby="database-title" className="card flex flex-col gap-3 p-4">
      <h2 id="database-title" className="flex items-center gap-2 font-semibold">
        <Database aria-hidden className="size-5 text-ember" /> This site saves data
      </h2>

      {data.rules.length > 0 && (
        <div>
          <h3 className="text-sm font-medium">Who can see and change the data</h3>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
            {data.rules.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
          <p className="hint mt-1.5">Every rule was tried for real on a test copy of the database before the build finished.</p>
        </div>
      )}

      {data.can_move && (
        <div className="flex flex-col items-start gap-2">
          <p className="text-sm">
            The site&apos;s content, such as its menu and prices, is still written in its pages. FORGE can move it into the database and add an admin
            page where you change it yourself. This uses one build, and you can undo it in the chat.
          </p>
          <Button busy={busy} onClick={moveContent}>
            Move the content into the database
          </Button>
        </div>
      )}

      {data.problem && <p className="rounded-lg bg-warn-soft px-3 py-2 text-sm text-warn">{data.problem}</p>}

      {available && !linked && (
        <div className="flex flex-col items-start gap-2">
          <p className="text-sm">
            {dashboard
              ? "Connect Supabase again to change this database."
              : "To save data, the site needs a database. Connect your Supabase account and FORGE sets one up there for you. The free plan is enough, and the data belongs to you."}
          </p>
          <a href={api.connectSupabaseUrl(projectId)} className={LINK_BUTTON_PRIMARY}>
            Connect Supabase
          </a>
          <p className="hint">
            Supabase asks you to approve FORGE. FORGE can then manage the projects in the organization you pick. You can
            disconnect at any time.
          </p>
        </div>
      )}

      {data.sql.length > 0 && (
        <details className="w-full text-sm">
          <summary className="cursor-pointer py-2 font-semibold">See the exact SQL that will be sent</summary>
          {data.sql.map((change) => (
            <figure key={change.name} className="mt-2">
              <figcaption className="hint">{change.name}</figcaption>
              <pre tabIndex={0} className="mt-1 max-h-72 overflow-auto rounded-lg border border-line bg-paper p-3 text-xs">
                {change.sql}
              </pre>
            </figure>
          ))}
        </details>
      )}

      {!data.problem && (waiting > 0 || data.can_push) && (linked || data.can_push) && (
        <div className="flex flex-col items-start gap-2">
          <p className="text-sm">
            {waiting === 0
              ? "The database is live, but the site is not connected to it yet."
              : `${plural(waiting, "database change")} ${waiting === 1 ? "is" : "are"} tested and waiting for your approval. ${
                  data.connected
                    ? "Until you approve, the site keeps using the database as it is."
                    : data.trial
                      ? "Until you approve, the preview saves in a trial database on FORGE's server."
                      : "Until you approve, the site shows its pages but cannot save anything."
                }`}
          </p>
          {moving.length > 0 && (
            <p className="text-sm">
              Goes along, as it is in the preview now: {moving.map(([table, rows]) => `${table.replaceAll("_", " ")} (${rows})`).join(", ")}.
              Accounts, orders and other things people saved while trying the preview stay behind.
            </p>
          )}
          <Button
            variant={available && !linked ? "secondary" : "primary"}
            busy={busy}
            disabled={!data.can_push}
            onClick={() => setConfirm("live")}
          >
            {waiting === 0 ? "Connect the site" : available && !linked ? "Use the team's project instead" : "Put the database live"}
          </Button>
          {busy && linked && (
            <p role="status" className="hint">
              This can take a few minutes the first time, while Supabase starts the project.
            </p>
          )}
        </div>
      )}

      {!data.problem && waiting === 0 && !data.can_push && data.applied.length > 0 && (
        <p className="rounded-lg bg-ok-soft px-3 py-2 text-sm text-ok">
          {justDone ? "Done. " : ""}The database is live and up to date.{" "}
          {data.connected
            ? "The site is connected to it: sign-up and saved data now work in the preview, and what is saved there is real."
            : linked
              ? "The site could not be rebuilt with it. Ask for any change to the site to build it again."
              : "The site is not connected to it yet: the server has no Supabase address and public key set."}
        </p>
      )}

      {linked && !data.problem && data.connected && data.login && (
        <div className="flex flex-col items-start gap-2">
          <p className="text-sm">
            {needsLogin
              ? "Nobody can open the live admin panel yet, because it has no login."
              : "Open the live admin panel by adding /admin to the site's address. There is no link to it on the site."}
          </p>
          <Button busy={busy} onClick={() => setConfirm("login")}>
            {needsLogin ? "Create your admin login" : "Set a new admin login"}
          </Button>
        </div>
      )}

      {linked && (
        <>
          <p className="hint">
            People can sign up on this site without confirming their email address, so an address may not be real.
          </p>
          <div className="flex flex-wrap items-center gap-x-5">
            {dashboard && (
              <a href={dashboard} target="_blank" rel="noreferrer" className="link inline-flex min-h-11 items-center">
                Open the project in Supabase
              </a>
            )}
            <button type="button" disabled={busy} onClick={() => setConfirm("disconnect")} className="plain-button">
              Disconnect Supabase
            </button>
          </div>
        </>
      )}

      <ErrorNote>{error}</ErrorNote>

      <ConfirmDialog
        open={confirm === "live"}
        title="Put the database live?"
        confirmLabel="Put it live"
        cancelLabel="Not now"
        form={needsLogin ? "admin-login" : undefined}
        onConfirm={needsLogin ? undefined : () => goLive()}
        onCancel={() => setConfirm("")}
      >
        {!linked
          ? "This creates the site's tables and access rules in the team's Supabase project."
          : dashboard
            ? "This sends the SQL shown on the card to this site's project in your Supabase account."
            : "This creates a free project for this site in your Supabase account and sends it the SQL shown on the card."}{" "}
        It is tested once more first, and nothing is sent if a test fails. It cannot be undone from here.
        {needsLogin && confirm === "live" && (
          <>
            <p className="mt-3">Choose the login you will open the site&apos;s admin panel with.</p>
            <LoginForm onSave={goLive} />
          </>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={confirm === "login"}
        title={needsLogin ? "Create your admin login?" : "Set a new admin login?"}
        confirmLabel="Save this login"
        cancelLabel="Not now"
        form="admin-login"
        onCancel={() => setConfirm("")}
      >
        {needsLogin
          ? "You will open the live site's admin panel with it."
          : "It replaces the login you have now. To keep your email address and change only the password, type the same address."}
        {confirm === "login" && <LoginForm onSave={(login) => run(() => api.setAdminLogin(projectId, login), false)} />}
      </ConfirmDialog>

      <ConfirmDialog
        open={confirm === "disconnect"}
        title="Disconnect Supabase?"
        confirmLabel="Disconnect"
        cancelLabel="Stay connected"
        onConfirm={() =>
          run(async () => {
            await api.disconnectSupabase();
            return api.database(projectId);
          }, false)
        }
        onCancel={() => setConfirm("")}
      >
        FORGE loses access to your Supabase account, for all your sites. Your projects and their data stay, and live
        sites keep working. You can connect again later.
      </ConfirmDialog>
    </section>
  );
}
