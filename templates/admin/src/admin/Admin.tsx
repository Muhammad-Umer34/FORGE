// The admin page, the same in every site FORGE builds. Do not edit: FORGE writes it again.
// tables.json says what is on it (read from the database), words.json has its words and may be translated.
// It hides nothing by itself: the database decides who is an admin and what an admin may do.
import { useCallback, useEffect, useId, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { SupabaseClient } from "@supabase/supabase-js";
import { supabase } from "@/integrations/supabase/client";
import tablesFile from "./tables.json";
import words from "./words.json";

type Column = {
  name: string;
  kind: "text" | "long" | "image" | "number" | "integer" | "bool" | "date" | "time" | "datetime" | "local" | "json" | "list" | "person" | "other";
  nullable: boolean;
  filled: boolean;
  auto: boolean;
  default?: string;
  decimals?: number;
  options?: string[];
  ref?: { table: string; column: string };
};
type Table = {
  name: string;
  ops: string[];
  key: string[];
  title: string | null;
  order: [string, boolean][];
  hide: string | null;
  goes_too: string[];
  columns: Column[];
};
type Row = Record<string, unknown>;
type Values = Record<string, string>;
type Problem = { code?: string; message: string };

const db = supabase as unknown as SupabaseClient | null;
const TABLES = tablesFile as unknown as Table[];
const NAMES = words.names as Record<string, string>;
const SIZE = 50;
const LANGUAGE = document.documentElement.lang || undefined;
const IN_PREVIEW = import.meta.env.VITE_SUPABASE_URL === window.location.origin;

const BUTTON =
  "inline-flex min-h-11 items-center justify-center rounded-(--radius) border border-muted-foreground bg-background px-4 text-sm font-medium text-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50";
const PRIMARY = BUTTON.replace("border-muted-foreground bg-background", "border-primary bg-primary")
  .replace("text-foreground hover:bg-muted", "text-primary-foreground hover:opacity-90");
const FIELD =
  "min-h-11 w-full rounded-(--radius) border border-muted-foreground bg-background px-3 py-2 text-base text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-70";

const fill = (text: string, values: Record<string, string | number>) =>
  Object.entries(values).reduce((all, [name, value]) => all.replace(`{${name}}`, () => String(value)), text);
const nameOf = (...path: string[]) => NAMES[path.join(".")] ?? path[path.length - 1].replace(/_/g, " ");

function explain({ code, message }: Problem): string {
  const known: Record<string, string> = {
    "23503": words.in_use, "23505": words.taken, "23514": words.not_allowed_value, "22P02": words.not_allowed_value, "23502": words.missing, "42501": words.may_not,
  };
  return (code && known[code]) || `${words.failed} (${message})`;
}

// ---------------------------------------------------------------- values: as the database has them, as a field has them, as people read them
function toField(column: Column, value: unknown): string {
  if (value === null || value === undefined) return "";
  if (column.kind === "json") return JSON.stringify(value, null, 2);
  if (column.kind === "list") return Array.isArray(value) ? value.join("\n") : String(value);
  if (column.kind === "local") return String(value).slice(0, 16);
  if (column.kind === "datetime") {
    const time = new Date(String(value));
    return new Date(time.getTime() - time.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
  }
  return String(value);
}

/** Throws SyntaxError for JSON that cannot be read. */
function toData(column: Column, text: string): unknown {
  if (column.kind === "bool") return text === "true";
  if (column.kind === "list") return text.split("\n").map((line) => line.trim()).filter(Boolean);
  if (column.kind === "json") return JSON.parse(text);
  if (column.kind === "datetime") return new Date(text).toISOString();
  return text;
}

const isText = (column: Column) => ["text", "long", "image"].includes(column.kind) && !column.options && !column.ref;
const isPicture = (value: unknown): value is string => typeof value === "string" && /^(https?:\/\/|\/(?!\/))/.test(value);

function toRead(table: Table, column: Column, value: unknown): string {
  if (value === null || value === undefined || value === "") return "";
  if (column.options) return nameOf(table.name, column.name, String(value));
  if (column.kind === "bool") return value ? words.yes : words.no;
  if (column.kind === "datetime" || column.kind === "local")
    return new Date(String(value)).toLocaleString(LANGUAGE, { dateStyle: "medium", timeStyle: "short" });
  if (column.decimals) return Number(value).toLocaleString(LANGUAGE, { minimumFractionDigits: column.decimals, maximumFractionDigits: column.decimals });
  if (column.kind === "date") return new Date(`${value}T00:00`).toLocaleDateString(LANGUAGE, { dateStyle: "medium" });
  if (column.kind === "list" && Array.isArray(value)) return value.join(", ");
  if (column.kind === "json") return JSON.stringify(value);
  return String(value);
}

const keyOf = (table: Table, row: Row) => Object.fromEntries(table.key.map((name) => [name, row[name]]));
const titleOf = (table: Table, row: Row) =>
  String((table.title && row[table.title]) || `${nameOf(table.name)} ${table.key.map((name) => String(row[name]).slice(0, 8)).join(" ")}`);

// ---------------------------------------------------------------- small parts
function Note({ children, alert }: { children: ReactNode; alert?: boolean }) {
  return (
    <div role={alert ? "alert" : "status"} className="flex flex-wrap items-center gap-3 rounded-(--radius) border border-foreground bg-muted px-4 py-3 text-sm text-foreground">
      {children}
    </div>
  );
}

/** What the rows point at, by name: {column: {id: title}}. A list that an admin may not see is left as it is. */
function useTitles(table: Table, rows: Row[]): Record<string, Record<string, string>> {
  const [titles, setTitles] = useState<Record<string, Record<string, string>>>({});
  useEffect(() => {
    let active = true;
    (async () => {
      const found: Record<string, Record<string, string>> = {};
      await Promise.all(
        table.columns.map(async (column) => {
          const target = TABLES.find((other) => other.name === column.ref?.table);
          const ids = [...new Set(rows.map((row) => row[column.name]).filter((id) => id !== null))];
          if (!db || !column.ref || !target || !ids.length) return;
          const { data } = await db.from(target.name).select("*").in(column.ref.column, ids);
          found[column.name] = Object.fromEntries((data ?? []).map((row: Row) => [String(row[column.ref!.column]), titleOf(target, row)]));
        }),
      );
      if (active) setTitles(found);
    })();
    return () => {
      active = false;
    };
  }, [table, rows]);
  return titles;
}

// ---------------------------------------------------------------- one list
function List({ table, where, onOpen }: { table: Table; where?: [string, unknown]; onOpen: (table: Table, row: Row | null) => void }) {
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [count, setCount] = useState(0);
  const [error, setError] = useState("");
  const titles = useTitles(table, rows ?? NO_ROWS);
  const searched = table.columns.filter(isText);
  const [column, value] = where ?? [];

  useEffect(() => {
    const wait = setTimeout(() => {
      setSearch(typed.trim());
      setPage(0);
    }, 300);
    return () => clearTimeout(wait);
  }, [typed]);

  useEffect(() => {
    let active = true;
    (async () => {
      let query = db!.from(table.name).select("*", { count: "exact" });
      if (column) query = query.eq(column, value);
      if (search) {
        const like = `"%${search.replace(/[\\%_]/g, "\\$&").replace(/[\\"]/g, "\\$&")}%"`;
        query = query.or(table.columns.filter(isText).map((one) => `${one.name}.ilike.${like}`).join(","));
      }
      for (const [name, ascending] of table.order) query = query.order(name, { ascending });
      const { data, count: all, error: problem } = await query.range(page * SIZE, page * SIZE + SIZE - 1);
      if (!active) return;
      if (problem && page > 0) return setPage(0); // the rows of this page were deleted
      setError(problem ? explain(problem) : "");
      setRows(data ?? []);
      setCount(all ?? 0);
    })();
    return () => {
      active = false;
    };
  }, [table, column, value, search, page, attempt]);

  const shown = table.columns.filter((one) => !["person", "json", "list"].includes(one.kind) && one.name !== column && !(one.auto && table.key.includes(one.name)));
  const first = shown.filter((one) => one.name === table.title);
  const columns = [...first, ...shown.filter((one) => one.name !== table.title && one.kind !== "long")].slice(0, 6);
  const Heading = where ? "h2" : "h1";

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Heading className={where ? "text-lg font-semibold" : "text-2xl font-semibold"}>{nameOf(table.name)}</Heading>
        {!where && table.ops.includes("insert") && (
          <button type="button" className={PRIMARY} onClick={() => onOpen(table, null)}>
            {words.add}
          </button>
        )}
      </div>
      {!where && searched.length > 0 && (
        <input type="search" aria-label={words.search} placeholder={words.search} value={typed} onChange={(e) => setTyped(e.target.value)} className={`${FIELD} max-w-sm`} />
      )}
      {error ? (
        <Note alert>
          {error}
          <button type="button" className={BUTTON} onClick={() => setAttempt(attempt + 1)}>
            {words.again}
          </button>
        </Note>
      ) : rows === null ? (
        <p role="status">{words.loading}</p>
      ) : rows.length === 0 ? (
        <p className="text-muted-foreground">{search ? words.none_found : words.none}</p>
      ) : (
        <div tabIndex={0} role="group" aria-label={nameOf(table.name)} className="relative overflow-x-auto rounded-(--radius) border border-border">
          <table className="w-full text-start text-sm">
            <thead className="bg-muted">
              <tr>
                {columns.map((one) => (
                  <th key={one.name} scope="col" className="px-4 py-3 text-start font-medium whitespace-nowrap">
                    {nameOf(table.name, one.name)}
                  </th>
                ))}
                <th scope="col" className="sticky end-0 bg-muted px-4 py-3">
                  <span className="sr-only">{words.open}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={table.key.length ? JSON.stringify(keyOf(table, row)) : index} className="border-t border-border">
                  {columns.map((one) => (
                    <td key={one.name} className="max-w-72 truncate px-4 py-2">
                      {one.kind === "image" && isPicture(row[one.name]) ? (
                        <img src={row[one.name] as string} alt="" className="size-11 rounded-(--radius) object-cover" />
                      ) : (
                        titles[one.name]?.[String(row[one.name])] ?? toRead(table, one, row[one.name])
                      )}
                    </td>
                  ))}
                  <td className="sticky end-0 bg-background px-4 py-2 text-end">
                    {table.key.length > 0 && (
                      <button type="button" className={BUTTON} aria-label={`${words.open}: ${titleOf(table, row)}`} onClick={() => onOpen(table, row)}>
                        {words.open}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {count > SIZE && !error && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <button type="button" className={BUTTON} disabled={page === 0} onClick={() => setPage(page - 1)}>
            {words.newer}
          </button>
          <span role="status">{fill(words.count, { from: page * SIZE + 1, to: Math.min(count, (page + 1) * SIZE), all: count })}</span>
          <button type="button" className={BUTTON} disabled={(page + 1) * SIZE >= count} onClick={() => setPage(page + 1)}>
            {words.older}
          </button>
        </div>
      )}
    </section>
  );
}
const NO_ROWS: Row[] = [];

// ---------------------------------------------------------------- one field of the form
function Field({ table, column, value, required, disabled, onChange }: {
  table: Table;
  column: Column;
  value: string;
  required: boolean;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const label = nameOf(table.name, column.name);
  const target = TABLES.find((other) => other.name === column.ref?.table);
  const [choices, setChoices] = useState<[string, string][] | null>(null);

  // shortcut: at most 1,000 rows to choose from (Supabase gives no more at once); add a search when a site needs it.
  useEffect(() => {
    if (!target || !column.ref) return;
    const { column: key } = column.ref;
    let active = true;
    db!.from(target.name).select("*").order(target.title ?? key).limit(1000).then(({ data }) => {
      if (active) setChoices(data && data.map((row: Row) => [String(row[key]), titleOf(target, row)]));
    });
    return () => {
      active = false;
    };
  }, [target, column]);

  const options = column.options?.map((one): [string, string] => [one, nameOf(table.name, column.name, one)]) ?? choices;
  const hint = column.kind === "list" ? words.one_per_line : column.kind === "image" ? words.picture : column.filled && column.default === undefined ? words.by_itself : "";
  const common = { id, required, disabled, value, "aria-describedby": hint ? `${id}-hint` : undefined, className: FIELD };
  const types: Partial<Record<Column["kind"], string>> = { number: "number", integer: "number", date: "date", time: "time", datetime: "datetime-local", local: "datetime-local" };

  if (column.kind === "bool")
    return (
      <div className="flex min-h-11 items-center gap-3">
        <input id={id} type="checkbox" checked={value === "true"} disabled={disabled} onChange={(e) => onChange(String(e.target.checked))} className="size-5 accent-primary" />
        <label htmlFor={id} className="font-medium">
          {label}
        </label>
      </div>
    );
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="font-medium">
        {label}
        {required && <span aria-hidden> *</span>}
      </label>
      {options ? (
        <select {...common} onChange={(e) => onChange(e.target.value)}>
          <option value="">{required ? words.choose : ""}</option>
          {value && !options.some(([one]) => one === value) && <option value={value}>{value}</option>}
          {options.map(([one, text]) => (
            <option key={one} value={one}>
              {text}
            </option>
          ))}
        </select>
      ) : ["long", "json", "list"].includes(column.kind) ? (
        <textarea {...common} rows={column.kind === "long" ? 4 : 6} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input {...common} type={types[column.kind] ?? "text"} step={column.kind === "number" ? "any" : undefined} onChange={(e) => onChange(e.target.value)} />
      )}
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-muted-foreground">
          {hint}
        </p>
      )}
      {column.kind === "image" && isPicture(value) && <img src={value} alt="" className="max-h-40 self-start rounded-(--radius) object-contain" />}
    </div>
  );
}

// ---------------------------------------------------------------- one row: look, change, delete, or add a new one
function Editor({ table, row, onDone, onOpen }: { table: Table; row: Row | null; onDone: (message: string) => void; onOpen: (table: Table, row: Row | null) => void }) {
  const [start] = useState<Values>(() => Object.fromEntries(table.columns.map((one) => [one.name, row ? toField(one, row[one.name]) : one.default ?? ""])));
  const [values, setValues] = useState(start);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [inUse, setInUse] = useState(false);
  const may = table.ops.includes(row ? "update" : "insert");
  const fields = table.columns.filter((one) => one.kind !== "person" && !one.auto);
  const facts = row ? table.columns.filter((one) => one.auto && !table.key.includes(one.name)) : [];

  /** An empty field is fine when the database has something for it. An empty text that was empty before stays. */
  const needed = (one: Column) =>
    !one.nullable && one.kind !== "bool" && one.kind !== "list" && !(row ? isText(one) && start[one.name] === "" : one.filled);

  async function run(work: () => PromiseLike<{ data: unknown[] | null; error: Problem | null }>, message: string) {
    setBusy(true);
    setError("");
    setInUse(false);
    try {
      const { data, error: problem } = await work();
      if (!problem && data?.length) return onDone(message);
      // The rules hide a row without an error: then nothing came back.
      setError(problem ? explain(problem) : words.gone);
      setInUse(problem?.code === "23503");
    } catch (problem) {
      setError(explain({ message: String(problem) }));
    } finally {
      setBusy(false);
    }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const sent: Row = {};
    for (const one of fields) {
      const text = values[one.name];
      if (row && text === start[one.name]) continue; // only what changed, so nobody else's change is undone
      try {
        if (text.trim() !== "") sent[one.name] = toData(one, text);
        else if (one.kind === "bool") sent[one.name] = false;
        else if (one.nullable && (row || one.default !== undefined || !one.filled)) sent[one.name] = null;
        else if (row || !one.filled) sent[one.name] = one.kind === "list" ? [] : text;
      } catch {
        return setError(fill(words.bad_json, { name: nameOf(table.name, one.name) }));
      }
    }
    if (row && !Object.keys(sent).length) return onDone("");
    if (!row) {
      const { data } = await db!.auth.getUser();
      for (const one of table.columns) if (one.kind === "person" && !one.nullable && !one.filled) sent[one.name] = data.user?.id;
    }
    await run(() => (row ? db!.from(table.name).update(sent).match(keyOf(table, row)).select() : db!.from(table.name).insert(sent).select()), words.saved);
  }

  async function remove() {
    const also = table.goes_too.length ? ` ${fill(words.goes_too, { lists: table.goes_too.map((one) => nameOf(one)).join(", ") })}` : "";
    if (!window.confirm(fill(words.sure, { name: titleOf(table, row!) }) + also)) return;
    await run(() => db!.from(table.name).delete().match(keyOf(table, row!)).select(), words.deleted);
  }

  return (
    <div className="flex flex-col gap-8">
      <section className="flex max-w-2xl flex-col gap-5">
        <button type="button" className={`${BUTTON} self-start`} onClick={() => onDone("")}>
          {words.back}
        </button>
        <h1 className="text-2xl font-semibold break-words">{row ? titleOf(table, row) : `${nameOf(table.name)}: ${words.add}`}</h1>
        {facts.length > 0 && (
          <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
            {facts.map((one) => (
              <div key={one.name}>
                <dt className="text-muted-foreground">{nameOf(table.name, one.name)}</dt>
                <dd>{toRead(table, one, row![one.name])}</dd>
              </div>
            ))}
          </dl>
        )}
        <form onSubmit={save} className="flex flex-col gap-5">
          {fields.map((one) => (
            <Field
              key={one.name}
              table={table}
              column={one}
              value={values[one.name]}
              required={needed(one)}
              disabled={!may || busy || (!!row && table.key.includes(one.name))}
              onChange={(value) => setValues((old) => ({ ...old, [one.name]: value }))}
            />
          ))}
          {error && (
            <Note alert>
              {error}
              {inUse && row && table.hide && row[table.hide] !== false && table.ops.includes("update") && (
                <button
                  type="button"
                  className={BUTTON}
                  onClick={() => run(() => db!.from(table.name).update({ [table.hide!]: false }).match(keyOf(table, row)).select(), words.hidden)}
                >
                  {words.hide}
                </button>
              )}
            </Note>
          )}
          <div className="flex flex-wrap gap-3">
            {may && (
              <button type="submit" className={PRIMARY} disabled={busy}>
                {busy ? words.saving : words.save}
              </button>
            )}
            {row && table.ops.includes("delete") && (
              <button type="button" className={BUTTON} disabled={busy} onClick={remove}>
                {words.delete}
              </button>
            )}
          </div>
        </form>
      </section>
      {row &&
        TABLES.flatMap((other) =>
          other.columns
            .filter((one) => one.ref?.table === table.name)
            .map((one) => <List key={`${other.name}.${one.name}`} table={other} where={[one.name, row[one.ref!.column]]} onOpen={onOpen} />),
        )}
    </div>
  );
}

/** Loads the row that the address names, so a reload and the browser's Back button work. */
function OpenRow({ table, address, onDone, onOpen }: { table: Table; address: string; onDone: (message: string) => void; onOpen: (table: Table, row: Row | null) => void }) {
  const [row, setRow] = useState<Row | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (address === "new") return;
    let active = true;
    let key: Row = {};
    try {
      key = Object.fromEntries(Object.entries(JSON.parse(address) as Row).filter(([name]) => table.key.includes(name)));
    } catch {
      // not an address this page made
    }
    if (!Object.keys(key).length) return setError(words.gone);
    db!.from(table.name).select("*").match(key).limit(1).then(({ data, error: problem }) => {
      if (!active) return;
      if (data?.length) setRow(data[0]);
      else setError(problem ? explain(problem) : words.gone);
    });
    return () => {
      active = false;
    };
  }, [table, address]);

  if (address === "new" || row) return <Editor table={table} row={row} onDone={onDone} onOpen={onOpen} />;
  if (!error) return <p role="status">{words.loading}</p>;
  return (
    <Note alert>
      {error}
      <button type="button" className={BUTTON} onClick={() => onDone("")}>
        {words.back}
      </button>
    </Note>
  );
}

// ---------------------------------------------------------------- the whole panel
function Panel() {
  const [params, setParams] = useSearchParams();
  const [done, setDone] = useState("");
  const table = TABLES.find((one) => one.name === params.get("list")) ?? TABLES[0];
  const address = params.get("row");
  const open = (next: Table, row: Row | null) => {
    setDone("");
    setParams({ list: next.name, row: row ? JSON.stringify(keyOf(next, row)) : "new" });
    window.scrollTo(0, 0);
  };
  if (!table) return <p className="p-6">{words.nothing}</p>;
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col md:flex-row">
      <nav aria-label={words.lists} className="flex gap-1 overflow-x-auto border-b border-border p-3 md:w-56 md:shrink-0 md:flex-col md:border-e md:border-b-0 md:py-6">
        {TABLES.map((one) => (
          <button
            key={one.name}
            type="button"
            aria-current={one === table ? "page" : undefined}
            onClick={() => {
              setDone("");
              setParams({ list: one.name });
            }}
            className={`min-h-11 rounded-(--radius) px-3 text-start text-sm whitespace-nowrap focus-visible:outline-2 focus-visible:outline-ring ${
              one === table ? "bg-primary font-semibold text-primary-foreground" : "hover:bg-muted"
            }`}
          >
            {nameOf(one.name)}
          </button>
        ))}
      </nav>
      <main className="flex min-w-0 flex-1 flex-col gap-5 p-4 md:p-6">
        {done && <Note>{done}</Note>}
        {address ? (
          <OpenRow
            key={`${table.name} ${address}`}
            table={table}
            address={address}
            onOpen={open}
            onDone={(message) => {
              setDone(message);
              setParams({ list: table.name });
            }}
          />
        ) : (
          <List key={table.name} table={table} onOpen={open} />
        )}
      </main>
    </div>
  );
}

function SignIn({ note, onSignedIn }: { note: string; onSignedIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const id = useId();
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const { error: problem } = await db!.auth.signInWithPassword({ email: email.trim(), password });
    setBusy(false);
    if (!problem) return onSignedIn();
    setError(problem.code === "invalid_credentials" ? words.wrong : explain({ message: problem.message }));
  }
  return (
    <main className="mx-auto flex w-full max-w-sm flex-col gap-5 p-6 pt-16">
      <h1 className="text-2xl font-semibold">{words.panel}</h1>
      {(note || IN_PREVIEW) && <Note>{note || words.from_forge}</Note>}
      <form onSubmit={submit} className="flex flex-col gap-5">
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-email`}>{words.email}</label>
          <input id={`${id}-email`} type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} className={FIELD} />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-password`}>{words.password}</label>
          <input id={`${id}-password`} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} className={FIELD} />
        </div>
        {error && <Note alert>{error}</Note>}
        <button type="submit" className={PRIMARY} disabled={busy}>
          {words.sign_in}
        </button>
      </form>
      <Link to="/" className="underline underline-offset-4">
        {words.site}
      </Link>
    </main>
  );
}

/** The one-time code of "Open admin panel", taken out of the address at once. It sits after "#", which is never sent to a server. */
function takeCode(): string | null {
  const code = new URLSearchParams(window.location.hash.slice(1)).get("open");
  if (code) window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  return code;
}

export default function Admin() {
  const [state, setState] = useState<"loading" | "out" | "other" | "in" | "failed">("loading");
  const [note, setNote] = useState("");

  const check = useCallback(async () => {
    if (!db) return;
    const code = takeCode();
    if (code) {
      const { error } = await db.auth.verifyOtp({ token_hash: code, type: "magiclink" });
      if (error) setNote(words.link_used);
    }
    const { data } = await db.auth.getSession();
    if (!data.session) return setState("out");
    const { data: admin, error } = await db.rpc("am_i_admin");
    setState(error ? "failed" : admin ? "in" : "other");
  }, []);

  useEffect(() => {
    check();
    const listening = db?.auth.onAuthStateChange((event) => {
      if (event === "SIGNED_OUT") setState("out"); // also in another tab
    });
    return () => listening?.data.subscription.unsubscribe();
  }, [check]);

  useEffect(() => {
    const before = document.title;
    document.title = words.panel;
    return () => {
      document.title = before;
    };
  }, []);

  if (!db) return <p className="p-6">{words.not_connected}</p>;
  if (state === "loading") return <p role="status" className="p-6">{words.loading}</p>;
  if (state === "out") return <SignIn note={note} onSignedIn={check} />;
  const signOut = (
    <button
      type="button"
      className={BUTTON}
      onClick={async () => {
        await db.auth.signOut({ scope: "local" });
        setNote("");
        setState("out");
      }}
    >
      {words.sign_out}
    </button>
  );
  if (state !== "in")
    return (
      <main className="mx-auto flex max-w-lg flex-col gap-5 p-6 pt-16">
        <h1 className="text-2xl font-semibold">{words.panel}</h1>
        <Note alert>{state === "other" ? words.not_admin : words.failed}</Note>
        <div className="flex flex-wrap gap-3">
          {state === "failed" && (
            <button type="button" className={PRIMARY} onClick={check}>
              {words.again}
            </button>
          )}
          {signOut}
        </div>
      </main>
    );
  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground">
      <header className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-border px-4 py-3">
        <p className="me-auto font-semibold">{words.panel}</p>
        <Link to="/" className="inline-flex min-h-11 items-center underline underline-offset-4">
          {words.site}
        </Link>
        {signOut}
      </header>
      <Panel />
    </div>
  );
}
