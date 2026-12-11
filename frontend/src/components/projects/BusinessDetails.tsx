// D:\FYP\FORGE-1\frontend\src\components\projects\BusinessDetails.tsx
"use client";

// "Your business details" (D-259, D-260): the owner's real name, logo, phone, links, photos and lists for their site.
// The form comes from the site's own list, so it asks only for what the site uses. "Update my site" puts the details
// into the pages by code; no AI sees them. Every check happens on the server; messages come back in plain words.

import { use, useCallback, useEffect, useId, useState } from "react";
import Link from "next/link";
import { StudioHeader } from "@/components/clarification/StudioHeader";
import { PageLoading } from "@/components/auth/RequireAuth";
import { ApiError } from "@/services/client";
import { listProjects } from "@/services/projects";
import {
  applyAndFollow, ApplyResult, deleteImage, DetailField, DetailImage, DetailsForm, getDetails, imageBlob, ItemField,
  saveDetails, SiteList, uploadImage, Values, Widget,
} from "@/services/businessDetails";
import { addRow } from "@/services/siteData";

const INPUT: Partial<Record<Widget, string>> = {
  email: "email", phone: "tel", url: "url", number: "number", money: "text", date: "date", time: "time",
  datetime: "datetime-local",
};
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
type Row = Record<string, unknown>;
type HourRow = { day: string; opens?: string; closes?: string; closed?: boolean };

const box = "w-full rounded-md border border-line bg-paper px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40";
const quiet = "text-[13px] font-medium text-ink-muted transition-colors duration-200 hover:text-ink disabled:opacity-40";
const ACCEPT = "image/png,image/jpeg,image/webp";

function hintText(hint: DetailField["hint"]): string {
  return hint === null || hint === undefined ? "" : String(hint);
}

function ImagePicker({ projectId, fieldKey, label, value, onChange, onError }: {
  projectId: string; fieldKey: string; label: string; value: unknown
  onChange: (id: string | null) => void; onError: (message: string) => void
}) {
  const id = useId();
  const [src, setSrc] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (typeof value !== "string" || !value) return;
    let url: string | null = null;
    let live = true;
    imageBlob(projectId, value).then((blob) => {
      url = URL.createObjectURL(blob);
      if (live) setSrc(url);
    }).catch(() => {});
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [projectId, value]);

  async function choose(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    try {
      const image: DetailImage = await uploadImage(projectId, fieldKey, file);
      onChange(image.id);
    } catch (e) {
      onError(e instanceof ApiError ? e.message : "The picture could not be uploaded.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (typeof value === "string") await deleteImage(projectId, value).catch(() => {});
    setSrc(null);
    onChange(null);
  }

  const shown = typeof value === "string" && value ? src : null;
  return (
    <div className="flex items-center gap-4">
      <div className="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-md border border-line bg-surface">
        {/* eslint-disable-next-line @next/next/no-img-element -- a local blob: preview; next/image cannot load it */}
        {shown ? <img src={shown} alt={`Your ${label.toLowerCase()}`} className="h-full w-full object-cover" />
          : <span className="text-[11px] text-ink-faint">No picture</span>}
      </div>
      <label htmlFor={id} className={`cursor-pointer rounded-md border border-line px-3 py-1.5 text-[13px] font-medium text-ink hover:bg-surface ${busy ? "opacity-50" : ""}`}>
        {busy ? "Uploading…" : shown ? "Replace" : "Upload"}
        <input id={id} type="file" accept={ACCEPT} className="sr-only" disabled={busy}
               onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {typeof value === "string" && value && <button type="button" className={quiet} onClick={remove}>Remove</button>}
      <span className="text-[12px] text-ink-faint">PNG, JPEG or WebP, up to 2 MB</span>
    </div>
  );
}

function Plain({ widget, id, value, onChange, hint, invalid }: {
  widget: Widget; id: string; value: unknown; onChange: (v: unknown) => void; hint?: string; invalid?: boolean
}) {
  if (widget === "boolean") {
    return <input id={id} type="checkbox" className="h-4 w-4 accent-ember" checked={value === true}
                  onChange={(e) => onChange(e.target.checked)} />;
  }
  if (widget === "long_text") {
    return <textarea id={id} rows={4} className={box} placeholder={hint} aria-invalid={invalid || undefined}
                     value={typeof value === "string" ? value : ""} onChange={(e) => onChange(e.target.value)} />;
  }
  const numeric = widget === "number";
  return <input id={id} type={INPUT[widget] ?? "text"} className={box} placeholder={hint} aria-invalid={invalid || undefined}
                value={value === null || value === undefined ? "" : String(value)}
                onChange={(e) => onChange(numeric && e.target.value !== "" ? Number(e.target.value) : e.target.value)} />;
}

/** The studio sends the shown names (components/social_networks.json); an id without a name is shown capitalised. */
const networkName = (n: string, names?: Record<string, string> | null) => names?.[n] ?? n.charAt(0).toUpperCase() + n.slice(1);

/** Only the networks the owner has: pick one, then type the name, handle or link; FORGE makes the full link. */
function Social({ networks, names, value, onChange }: {
  networks: string[]; names?: Record<string, string> | null; value: unknown; onChange: (v: unknown) => void
}) {
  const links = (value && typeof value === "object" ? value : {}) as Record<string, string>;
  const [added, setAdded] = useState<string[]>(() => networks.filter((n) => n in links));
  const [focus, setFocus] = useState<string | null>(null);
  const left = networks.filter((n) => !added.includes(n));
  const drop = (n: string) => {
    setAdded((a) => a.filter((x) => x !== n));
    const { [n]: _gone, ...rest } = links;
    void _gone;
    onChange(rest);
  };
  return (
    <div className="space-y-3">
      {added.map((n) => (
        <div key={n} className="flex items-end gap-3">
          <label className="flex-1 text-[13px] text-ink-muted">
            {networkName(n, names)}
            <input type="text" autoFocus={focus === n} className={`mt-1 ${box}`} value={links[n] ?? ""}
                   placeholder={n === "whatsapp" ? "0300 1234567" : "@yourname or a link"}
                   onChange={(e) => onChange({ ...links, [n]: e.target.value })} />
          </label>
          <button type="button" className={`mb-2 ${quiet}`} onClick={() => drop(n)}>Remove</button>
        </div>
      ))}
      {added.length === 0 && <p className="text-[13px] text-ink-faint">No links yet. Add only the ones you use.</p>}
      {left.length > 0 && (
        <select aria-label="Add a social link" value="" className={`${box} w-auto`}
                onChange={(e) => { if (e.target.value) { setAdded((a) => [...a, e.target.value]); setFocus(e.target.value); } }}>
          <option value="">+ Add a link…</option>
          {left.map((n) => <option key={n} value={n}>{networkName(n, names)}</option>)}
        </select>
      )}
    </div>
  );
}

const DAY_SETS: { label: string; days: string[] }[] = [
  { label: "Every day", days: DAYS },
  { label: "Mon to Fri", days: DAYS.slice(0, 5) },
  { label: "Sat and Sun", days: DAYS.slice(5) },
];

/** Opening hours (D-278): type the hours once, press a button to set them for a group of days, then change a single
 *  day if it differs. A closing time earlier than the opening time means "after midnight" (5 pm to 2 am). */
function Hours({ value, onChange }: { value: unknown; onChange: (v: unknown) => void }) {
  const rows = new Map((Array.isArray(value) ? (value as HourRow[]) : []).map((r) => [r.day, r]));
  const [fill, setFill] = useState({ opens: "09:00", closes: "18:00" });
  const emit = (next: Map<string, HourRow>) => onChange(DAYS.filter((d) => next.has(d)).map((d) => next.get(d)));
  const set = (day: string, change: Partial<HourRow> | null) => {
    const next = new Map(rows);
    if (change === null) next.delete(day);
    else next.set(day, { ...(next.get(day) ?? { day }), ...change });
    emit(next);
  };
  const apply = (days: string[]) => {
    const next = new Map(rows);
    days.forEach((d) => next.set(d, { day: d, opens: fill.opens, closes: fill.closes }));
    emit(next);
  };
  const late = (r?: HourRow) => !!r && !r.closed && !!r.opens && !!r.closes && r.closes < r.opens;
  const fillLate = fill.closes < fill.opens;
  return (
    <div className="space-y-4">
      <div className="rounded-lg bg-surface px-4 py-3">
        <p className="text-[13px] font-medium text-ink">Set the same hours for several days</p>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[14px]">
          <input type="time" aria-label="Opens" className={`${box} w-32`} value={fill.opens}
                 onChange={(e) => setFill({ ...fill, opens: e.target.value })} />
          <span className="text-ink-faint">to</span>
          <input type="time" aria-label="Closes" className={`${box} w-32`} value={fill.closes}
                 onChange={(e) => setFill({ ...fill, closes: e.target.value })} />
        </div>
        {fillLate && <p className="mt-1.5 text-[12px] text-ink-muted">Closes after midnight, on the next day.</p>}
        <div className="mt-2 flex flex-wrap gap-2">
          {DAY_SETS.map((d) => (
            <button key={d.label} type="button" disabled={!fill.opens || !fill.closes || fill.opens === fill.closes}
                    onClick={() => apply(d.days)}
                    className="rounded-md border border-line px-3 py-1.5 text-[13px] text-ink transition-colors duration-200 hover:border-ink-faint hover:bg-paper disabled:opacity-40">
              {d.label}
            </button>
          ))}
        </div>
      </div>
      <div className="space-y-2">
        {DAYS.map((day) => {
          const r = rows.get(day);
          return (
            <div key={day} className="flex flex-wrap items-center gap-3 text-[14px]">
              <span className="w-24 text-ink">{day}</span>
              <label className="flex items-center gap-1.5 text-[13px] text-ink-muted">
                <input type="checkbox" className="accent-ember" checked={!!r?.closed}
                       onChange={(e) => set(day, e.target.checked ? { closed: true, opens: undefined, closes: undefined } : null)} />
                Closed
              </label>
              {!r?.closed && (
                <>
                  <input type="time" aria-label={`${day} opens`} className={`${box} w-32`} value={r?.opens ?? ""}
                         onChange={(e) => set(day, { opens: e.target.value, closed: undefined })} />
                  <span className="text-ink-faint">to</span>
                  <input type="time" aria-label={`${day} closes`} className={`${box} w-32`} value={r?.closes ?? ""}
                         onChange={(e) => set(day, { closes: e.target.value, closed: undefined })} />
                  {late(r) && <span className="text-[12px] text-ink-muted">closes the next day</span>}
                </>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ListField({ field, value, onChange, projectId, onError }: {
  field: DetailField; value: unknown; onChange: (v: unknown) => void; projectId: string; onError: (m: string) => void
}) {
  const words = field.items.length === 0;
  const rows = Array.isArray(value) ? (value as unknown[]) : [];
  const put = (n: number, row: unknown) => onChange(rows.map((r, i) => (i === n ? row : r)));
  const move = (n: number, by: number) => {
    const to = n + by;
    if (to < 0 || to >= rows.length) return;
    const next = [...rows];
    [next[n], next[to]] = [next[to], next[n]];
    onChange(next);
  };
  // A list with a picture per item (a gallery, a portfolio): several photos at once, one new item each (D-270)
  const picture = field.items.find((i) => i.widget === "image");
  const [adding, setAdding] = useState<string | null>(null);
  const addMany = async (files: FileList | null) => {
    if (!picture || !files?.length) return;
    const added: Row[] = [];
    for (const [n, file] of Array.from(files).entries()) {
      setAdding(`Uploading ${n + 1} of ${files.length}…`);
      try {
        added.push({ [picture.name]: (await uploadImage(projectId, `${field.key}.${picture.name}`, file)).id });
      } catch (e) {
        onError(e instanceof ApiError ? e.message : `"${file.name}" could not be uploaded.`);
      }
    }
    setAdding(null);
    if (added.length) onChange([...rows, ...added]);
  };
  return (
    <div className="space-y-3">
      {rows.map((row, n) => (
        <div key={n} className="rounded-lg border border-line p-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[12px] font-medium text-ink-faint">Item {n + 1}</span>
            <span className="flex items-center gap-3">
              <button type="button" className={quiet} disabled={n === 0} onClick={() => move(n, -1)}
                      aria-label={`Move item ${n + 1} up`}>↑</button>
              <button type="button" className={quiet} disabled={n === rows.length - 1} onClick={() => move(n, 1)}
                      aria-label={`Move item ${n + 1} down`}>↓</button>
              <button type="button" className={quiet} onClick={() => onChange(rows.filter((_, i) => i !== n))}>Remove</button>
            </span>
          </div>
          {words ? (
            <input className={box} aria-label={`${field.label} ${n + 1}`} value={typeof row === "string" ? row : ""}
                   onChange={(e) => put(n, e.target.value)} />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {field.items.map((item: ItemField) => {
                const r = (row && typeof row === "object" ? row : {}) as Row;
                const id = `${field.key}-${n}-${item.name}`;
                return (
                  <label key={item.name} htmlFor={id} className={`text-[13px] text-ink-muted ${item.widget === "long_text" ? "sm:col-span-2" : ""}`}>
                    {item.label}{item.required && <span aria-hidden="true" className="text-alert"> *</span>}
                    <div className="mt-1">
                      {item.widget === "image" ? (
                        <ImagePicker projectId={projectId} fieldKey={`${field.key}.${item.name}`} label={item.label}
                                     value={r[item.name]} onChange={(v) => put(n, { ...r, [item.name]: v })} onError={onError} />
                      ) : (
                        <Plain widget={item.widget} id={id} value={r[item.name]}
                               onChange={(v) => put(n, { ...r, [item.name]: v })} />
                      )}
                    </div>
                  </label>
                );
              })}
            </div>
          )}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => onChange([...rows, words ? "" : {}])}
                className="rounded-md border border-line px-3 py-1.5 text-[13px] font-medium text-ink hover:bg-surface">
          Add {words ? "one" : "an item"}
        </button>
        {picture && (
          <label className="cursor-pointer rounded-md border border-line px-3 py-1.5 text-[13px] font-medium text-ink hover:bg-surface">
            Add several photos
            <input type="file" multiple accept="image/png,image/jpeg,image/webp" className="sr-only"
                   onChange={(e) => { void addMany(e.target.files); e.target.value = ""; }} />
          </label>
        )}
        {adding && <span role="status" className="text-[12px] text-ink-muted">{adding}</span>}
      </div>
    </div>
  );
}

// "Your menu" (friend test): lists of things for sale live on the Site data page; this card says so, and adds one
// item at a time through the same endpoint that page uses, so its checks apply. Photos stay on Site data.
function SiteListCard({ projectId, list }: { projectId: string; list: SiteList }) {
  const name = list.label.toLowerCase();
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [count, setCount] = useState<number | null>(list.rows);
  const [added, setAdded] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const first = list.columns.find((c) => c.name === "name" || c.name === "title")?.name ?? list.columns[0]?.name;

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {};
    for (const c of list.columns) if (draft[c.name]?.trim()) body[c.name] = draft[c.name].trim();
    try {
      await addRow(projectId, list.table, body);
      setAdded((a) => [String(body[first ?? ""] ?? "New item"), ...a]);
      setCount((n) => (n ?? 0) + 1);
      setDraft({});
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That did not work. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby={`list-${list.table}`} className="rounded-lg border border-line bg-surface px-5 py-5">
      <h2 id={`list-${list.table}`} className="font-display text-[1.3rem] text-ink">Your {name}</h2>
      <p className="mt-1 text-[14px] text-ink-muted">
        {count === null ? `Your ${name} is kept on the Site data page.`
          : `${count} ${count === 1 ? "item" : "items"} saved now. They are kept on the Site data page, where you can also change them and add photos.`}
      </p>
      <Link href={`/projects/${projectId}/data`}
            className="mt-3 inline-block text-[14px] font-medium text-ember-strong underline-offset-2 hover:underline">
        Open Site data
      </Link>
      <form onSubmit={add} className="mt-4 grid gap-3 sm:grid-cols-2">
        {list.columns.map((c) => (
          <label key={c.name} className={`block text-[13px] text-ink-muted ${c.type === "long_text" ? "sm:col-span-2" : ""}`}>
            {c.label}{c.required ? " *" : ""}
            {c.type === "choice" ? (
              <select className={box} value={draft[c.name] ?? ""} onChange={(e) => setDraft({ ...draft, [c.name]: e.target.value })}>
                <option value="">Choose…</option>
                {c.options.map((o) => <option key={o}>{o}</option>)}
              </select>
            ) : (
              <input className={box} type={["money", "number", "duration"].includes(c.type) ? "number" : "text"}
                     step="any" min={["money", "number", "duration"].includes(c.type) ? 0 : undefined}
                     value={draft[c.name] ?? ""} onChange={(e) => setDraft({ ...draft, [c.name]: e.target.value })} />
            )}
          </label>
        ))}
        <div className="sm:col-span-2">
          <button type="submit" disabled={busy} className={quiet}>{busy ? "Adding…" : `Add to ${name}`}</button>
        </div>
      </form>
      {error && <p role="alert" className="mt-3 rounded-lg bg-alert-soft px-4 py-2 text-[14px] text-alert">{error}</p>}
      {added.length > 0 && (
        <ul aria-label="Just added" className="mt-3 list-disc pl-5 text-[14px] text-ink-muted">
          {added.map((n, i) => <li key={i}>{n}</li>)}
        </ul>
      )}
    </section>
  );
}

export function BusinessDetails({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = use(params);
  const [projectName, setProjectName] = useState<string | undefined>();
  const [form, setForm] = useState<DetailsForm | null>(null);
  const [values, setValues] = useState<Values>({});
  const [missing, setMissing] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "apply" | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string; field?: string } | null>(null);
  const [applied, setApplied] = useState<ApplyResult | null>(null);
  const [applyStep, setApplyStep] = useState<string | null>(null);   // the backend's current step (D-470)

  const load = useCallback(() => getDetails(projectId).then((f) => { setForm(f); setValues(f.values); })
    .catch((e) => setMissing(e instanceof ApiError ? e.message : "Your business details could not be opened.")), [projectId]);

  useEffect(() => {
    listProjects().then((ps) => setProjectName(ps.find((p) => p.id === projectId)?.name)).catch(() => {});
    load();
  }, [projectId, load]);

  const set = (key: string, value: unknown) => setValues((v) => ({ ...v, [key]: value }));
  const fail = (e: unknown) => setMessage({
    ok: false, text: e instanceof ApiError ? e.message : "That did not work. Please try again.",
    field: e instanceof ApiError ? e.code : undefined,
  });

  async function save(): Promise<boolean> {
    setMessage(null);
    try {
      const counts = await saveDetails(projectId, values);
      setForm((f) => (f ? { ...f, ...counts } : f));
      return true;
    } catch (e) {
      fail(e);
      return false;
    }
  }

  async function onSave() {
    setBusy("save");
    if (await save()) setMessage({ ok: true, text: "Saved. Use “Update my site” to show them on your site." });
    setBusy(null);
  }

  async function onApply() {
    setBusy("apply");
    setApplied(null);
    setApplyStep(null);
    if (await save()) {
      try {
        const result = await applyAndFollow(projectId, setApplyStep);
        setApplied(result);
        setMessage({ ok: true, text: "Your site now shows your details." });
      } catch (e) {
        fail(e);
      }
    }
    setBusy(null);
  }

  const field = (f: DetailField) => {
    const id = `detail-${f.key}`;
    const invalid = message?.field === f.key;
    return (
      <div key={f.key}>
        <label htmlFor={id} className="text-[14px] font-medium text-ink">
          {f.label}{f.required && <span aria-hidden="true" className="text-alert"> *</span>}
          {f.required && <span className="sr-only"> (required)</span>}
        </label>
        <div className="mt-1.5">
          {f.widget === "image" ? (
            <ImagePicker projectId={projectId} fieldKey={f.key} label={f.label} value={values[f.key]}
                         onChange={(v) => set(f.key, v)} onError={(text) => setMessage({ ok: false, text, field: f.key })} />
          ) : f.widget === "list" ? (
            <ListField field={f} value={values[f.key]} onChange={(v) => set(f.key, v)} projectId={projectId}
                       onError={(text) => setMessage({ ok: false, text, field: f.key })} />
          ) : f.widget === "social" ? (
            <Social networks={f.networks ?? []} names={f.network_names} value={values[f.key]} onChange={(v) => set(f.key, v)} />
          ) : f.widget === "hours" ? (
            <Hours value={values[f.key]} onChange={(v) => set(f.key, v)} />
          ) : (
            <Plain widget={f.widget} id={id} value={values[f.key]} onChange={(v) => set(f.key, v)}
                   hint={hintText(f.hint)} invalid={invalid} />
          )}
        </div>
        {invalid && <p className="mt-1 text-[13px] text-alert">{message?.text}</p>}
      </div>
    );
  };

  return (
    <>
      <StudioHeader projectName={projectName} />
      <main id="main" className="mx-auto w-full max-w-3xl flex-1 px-5 pt-10 pb-16 sm:px-8">
        <Link href={`/projects/${projectId}`} className={quiet}>← Back to the studio</Link>
        <h1 className="mt-4 font-display text-[2.2rem] leading-tight text-ink">Your business details</h1>

        {missing ? (
          <p className="mt-8 rounded-lg border border-line bg-surface px-5 py-4 text-[15px] text-ink">{missing}</p>
        ) : !form ? (
          <PageLoading label="Opening your business details" />
        ) : (
          <>
            <p className="mt-2 max-w-[62ch] text-[15px] text-ink-muted">
              Your site shows samples until you add your own details. FORGE asks only for what your site uses, and
              puts them into the pages itself: no AI sees them.
            </p>
            <p className="mt-3 text-[14px] text-ink" aria-live="polite">
              {form.required_filled} of {form.required_total} required details added
            </p>

            <div className="mt-8 space-y-6">
              {form.site_lists.map((l) => <SiteListCard key={l.table} projectId={projectId} list={l} />)}
            </div>

            <form className="mt-8 space-y-10" onSubmit={(e) => { e.preventDefault(); onApply(); }}>
              {form.groups.map((g) => (
                <section key={g.id} aria-labelledby={`group-${g.id}`}>
                  <h2 id={`group-${g.id}`} className="text-[12px] font-medium uppercase tracking-wide text-ink-faint">{g.title}</h2>
                  <div className="mt-4 space-y-6">{g.fields.map(field)}</div>
                </section>
              ))}
              {form.site_data_names.length > 0 && (
                <p className="rounded-lg bg-surface px-4 py-3 text-[14px] text-ink-muted">
                  Your {form.site_data_names.map((n) => n.toLowerCase()).join(", ")} are managed on the{" "}
                  <Link href={`/projects/${projectId}/data`} className="font-medium text-ember-strong underline-offset-2 hover:underline">
                    Site data
                  </Link>{" "}page.
                </p>
              )}

              {message && !message.field && (
                <p role={message.ok ? "status" : "alert"}
                   className={`rounded-lg px-4 py-2.5 text-[14px] ${message.ok ? "bg-positive/10 text-ink" : "bg-alert-soft text-alert"}`}>
                  {message.text}
                </p>
              )}
              {message?.field && !message.ok && (
                <p role="alert" className="rounded-lg bg-alert-soft px-4 py-2.5 text-[14px] text-alert">{message.text}</p>
              )}
              {busy === "apply" && (
                <p role="status" className="text-[14px] text-ink-muted">{applyStep ? `${applyStep}…` : "Updating your site… this usually takes about a minute."}</p>
              )}
              {applied && (
                <ul aria-label="What was done" className="space-y-1 text-[14px] text-ink-muted">
                  {applied.steps.map((s, i) => <li key={i}>{s}</li>)}
                  <li>
                    <Link href={`/projects/${projectId}`} className="font-medium text-ember-strong underline-offset-2 hover:underline">
                      See your site in the studio
                    </Link>
                  </li>
                </ul>
              )}

              <div className="flex flex-wrap items-center gap-4">
                <button type="submit" disabled={busy !== null}
                        className="rounded-lg bg-ink px-4 py-2 text-[14px] font-medium text-paper hover:bg-ember-strong disabled:opacity-50">
                  {busy === "apply" ? "Updating…" : "Update my site"}
                </button>
                <button type="button" onClick={onSave} disabled={busy !== null} className={quiet}>
                  {busy === "save" ? "Saving…" : "Save without updating"}
                </button>
              </div>
            </form>
          </>
        )}
      </main>
    </>
  );
}
