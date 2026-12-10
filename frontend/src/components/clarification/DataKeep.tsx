// D:\FYP\FORGE-1\frontend\src\components\clarification\DataKeep.tsx
"use client";

// "What your site will keep" (D-244): every list the site stores, its fields and rules, in the owner's words (all
// text comes from code). Before approval the owner can add or remove a field, make one required, turn a rule on or
// off, change a rule's number, add a rule (data blocks), or undo. Every edit is applied by code on the server; nothing here calls a model.

import { useState } from "react";
import { DataEdit, DataTable } from "@/types/request";

interface DataKeepProps {
  tables: DataTable[];
  types: string[];
  editsLeft: number;
  canUndo: boolean;
  readOnly: boolean;
  busy: boolean;
  onEdit: (edit: DataEdit) => void;
}

const ROLE_WORDS: Record<DataTable["role"], string> = {
  submission: "Visitors send these",
  catalogue: "You manage these",
  setting: "Your settings",
};

const small = "text-[13px] font-medium text-ink-muted transition-colors duration-200 hover:text-ink disabled:opacity-50";

function AddField({ table, types, busy, onEdit, onClose }: {
  table: DataTable; types: string[]; busy: boolean; onEdit: (e: DataEdit) => void; onClose: () => void;
}) {
  const [label, setLabel] = useState("");
  const [type, setType] = useState(types[0] ?? "Short text");
  const [options, setOptions] = useState("");
  const [required, setRequired] = useState(false);
  const isChoice = type === "Choice from a list";
  const choices = options.split(",").map((o) => o.trim()).filter(Boolean);
  const ready = label.trim().length > 0 && (!isChoice || choices.length >= 2);
  const id = `add-${table.name}`;
  return (
    <form
      className="mt-3 grid gap-3 rounded-lg border border-line bg-surface p-4 sm:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (!ready) return;
        onEdit({ op: "add_field", entity: table.name, label: label.trim(), type, required,
                 options: isChoice ? choices : [] });
        onClose();
      }}
    >
      <label className="text-[13px] text-ink-muted" htmlFor={`${id}-label`}>
        Field name
        <input id={`${id}-label`} autoFocus maxLength={60} value={label} onChange={(e) => setLabel(e.target.value)}
               placeholder="For example: Hair length"
               className="mt-1 block w-full rounded-md border border-line bg-paper px-3 py-2 text-[14px] text-ink focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40" />
      </label>
      <label className="text-[13px] text-ink-muted" htmlFor={`${id}-type`}>
        Kind of answer
        <select id={`${id}-type`} value={type} onChange={(e) => setType(e.target.value)}
                className="mt-1 block w-full rounded-md border border-line bg-paper px-3 py-2 text-[14px] text-ink focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40">
          {types.map((t) => <option key={t}>{t}</option>)}
        </select>
      </label>
      {isChoice && (
        <label className="text-[13px] text-ink-muted sm:col-span-2" htmlFor={`${id}-options`}>
          Answers to pick from, separated by commas
          <input id={`${id}-options`} value={options} onChange={(e) => setOptions(e.target.value)}
                 placeholder="Short, Medium, Long"
                 className="mt-1 block w-full rounded-md border border-line bg-paper px-3 py-2 text-[14px] text-ink focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40" />
        </label>
      )}
      <label className="flex items-center gap-2 text-[14px] text-ink">
        <input type="checkbox" checked={required} aria-label="Visitors must fill it in" onChange={(e) => setRequired(e.target.checked)} />
        Visitors must fill it in
      </label>
      <div className="flex items-center gap-4 sm:justify-end">
        <button type="submit" disabled={busy || !ready}
                className="rounded-lg bg-ink px-4 py-2 text-[13px] font-medium text-paper hover:bg-ember-strong disabled:cursor-not-allowed disabled:bg-surface-sunk disabled:text-ink-faint">
          Add field
        </button>
        <button type="button" onClick={onClose} className={small}>Cancel</button>
      </div>
    </form>
  );
}

const NUMBER_TYPES = new Set(["number", "money", "duration"]);
const OPS: [string, string][] = [["sum", "plus"], ["difference", "minus"], ["product", "times"], ["min", "the smaller of"], ["max", "the larger of"]];
const pick = "mt-1 block w-full rounded-md border border-line bg-paper px-3 py-2 text-[14px] text-ink focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40";

/** "+ Add a rule": a sentence shape with its blanks as drop-downs; code checks it like the planner's own rules. */
function AddRule({ table, tables, busy, onEdit, onClose }: {
  table: DataTable; tables: DataTable[]; busy: boolean; onEdit: (e: DataEdit) => void; onClose: () => void;
}) {
  const [kind, setKind] = useState<"unique_together" | "computed" | "narrows">("unique_together");
  const [chosen, setChosen] = useState<string[]>([]);
  const [target, setTarget] = useState("");
  const [op, setOp] = useState("sum");
  const [terms, setTerms] = useState<string[]>(["", ""]);
  const [field, setField] = useState("");
  const [by, setBy] = useState("");
  const [match, setMatch] = useState("");
  const own = table.fields.filter((f) => f.name !== "status");
  const links = own.filter((f) => f.type === "reference");
  const linked = (name: string) => tables.find((t) => t.name === own.find((f) => f.name === name)?.reference);
  const numbers = own.filter((f) => NUMBER_TYPES.has(f.type ?? ""));
  const termChoices = [
    ...numbers.filter((f) => f.name !== target).map((f) => [f.name, f.label]),
    ...links.flatMap((l) => (linked(l.name)?.fields ?? []).filter((f) => NUMBER_TYPES.has(f.type ?? ""))
      .map((f) => [`${l.name}.${f.name}`, `${l.label}'s ${f.label}`])),
  ];
  const id = `rule-${table.name}`;
  const params = kind === "unique_together" ? { fields: chosen }
    : kind === "computed" ? { target, op, terms: terms.filter(Boolean) } : { field, by, match };
  const ready = kind === "unique_together" ? chosen.length >= 1 && chosen.length <= 5
    : kind === "computed" ? !!target && terms.filter(Boolean).length >= 2 : !!field && !!by && !!match;
  return (
    <form className="mt-3 grid gap-3 rounded-lg border border-line bg-surface p-4"
          onSubmit={(e) => { e.preventDefault(); if (!ready) return; onEdit({ op: "add_rule", entity: table.name, kind, params }); onClose(); }}>
      <label className="text-[13px] text-ink-muted" htmlFor={`${id}-kind`}>
        Kind of rule
        <select id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} className={pick}>
          <option value="unique_together">No two {table.label} with the same …</option>
          <option value="computed">A value worked out from others</option>
          <option value="narrows">One choice narrows another</option>
        </select>
      </label>
      {kind === "unique_together" && (
        <fieldset className="text-[13px] text-ink-muted">
          <legend>Pick 1 to 5 fields that no two {table.label} may share</legend>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
            {own.map((f) => (
              <label key={f.name} className="flex items-center gap-2 text-[14px] text-ink">
                <input type="checkbox" checked={chosen.includes(f.name)}
                       onChange={(e) => setChosen((c) => e.target.checked ? [...c, f.name] : c.filter((x) => x !== f.name))} />
                {f.label}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {kind === "computed" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-[13px] text-ink-muted" htmlFor={`${id}-target`}>
            Worked out value
            <select id={`${id}-target`} value={target} onChange={(e) => setTarget(e.target.value)} className={pick}>
              <option value="">Choose…</option>
              {numbers.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
            </select>
          </label>
          <label className="text-[13px] text-ink-muted" htmlFor={`${id}-op`}>
            How
            <select id={`${id}-op`} value={op} onChange={(e) => setOp(e.target.value)} className={pick}>
              {OPS.map(([v, words]) => <option key={v} value={v}>{words}</option>)}
            </select>
          </label>
          {terms.map((t, i) => (
            <label key={i} className="text-[13px] text-ink-muted" htmlFor={`${id}-term-${i}`}>
              From {i + 1}
              <select id={`${id}-term-${i}`} value={t} className={pick}
                      onChange={(e) => setTerms((all) => all.map((x, j) => j === i ? e.target.value : x))}>
                <option value="">Choose…</option>
                {termChoices.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
              </select>
            </label>
          ))}
          {terms.length < 5 && (
            <button type="button" className={`${small} justify-self-start`} onClick={() => setTerms((all) => [...all, ""])}>+ Another value</button>
          )}
        </div>
      )}
      {kind === "narrows" && (
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-[13px] text-ink-muted" htmlFor={`${id}-field`}>
            Only show
            <select id={`${id}-field`} value={field} onChange={(e) => { setField(e.target.value); setMatch(""); }} className={pick}>
              <option value="">Choose…</option>
              {links.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
            </select>
          </label>
          <label className="text-[13px] text-ink-muted" htmlFor={`${id}-match`}>
            whose
            <select id={`${id}-match`} value={match} onChange={(e) => setMatch(e.target.value)} className={pick}>
              <option value="">Choose…</option>
              {(linked(field)?.fields ?? []).map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
            </select>
          </label>
          <label className="text-[13px] text-ink-muted" htmlFor={`${id}-by`}>
            is the chosen
            <select id={`${id}-by`} value={by} onChange={(e) => setBy(e.target.value)} className={pick}>
              <option value="">Choose…</option>
              {own.filter((f) => f.name !== field).map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
            </select>
          </label>
        </div>
      )}
      <div className="flex items-center gap-4">
        <button type="submit" disabled={busy || !ready}
                className="rounded-lg bg-ink px-4 py-2 text-[13px] font-medium text-paper hover:bg-ember-strong disabled:cursor-not-allowed disabled:bg-surface-sunk disabled:text-ink-faint">
          Add rule
        </button>
        <button type="button" onClick={onClose} className={small}>Cancel</button>
      </div>
    </form>
  );
}

function RuleNumber({ table, rule, busy, onEdit }: {
  table: DataTable; rule: DataTable["rules"][number]; busy: boolean; onEdit: (e: DataEdit) => void;
}) {
  const n = rule.number!;
  const [value, setValue] = useState(String(n.value));
  const parsed = Number(value);
  const valid = value.trim() !== "" && Number.isFinite(parsed) && parsed >= n.min && parsed <= n.max;
  const id = `num-${rule.rule_id}`;
  return (
    <span className="ml-1 inline-flex items-center gap-2">
      <label htmlFor={id} className="sr-only">Number for: {rule.label}</label>
      <input id={id} type="number" min={n.min} max={n.max} value={value} disabled={busy}
             onChange={(e) => setValue(e.target.value)}
             className="w-20 rounded-md border border-line bg-paper px-2 py-1 text-[13px] text-ink focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40" />
      <span className="text-[12px] text-ink-faint">{n.unit}</span>
      {valid && parsed !== n.value && (
        <button type="button" disabled={busy} className={small}
                onClick={() => onEdit({ op: "set_number", entity: table.name, rule_id: rule.rule_id, value: parsed })}>
          Save
        </button>
      )}
    </span>
  );
}

export function DataKeep({ tables, types, editsLeft, canUndo, readOnly, busy, onEdit }: DataKeepProps) {
  const [adding, setAdding] = useState<string | null>(null);
  const [ruling, setRuling] = useState<string | null>(null);
  const editable = !readOnly && editsLeft > 0;
  return (
    <div className="space-y-6">
      {!readOnly && (
        <p className="text-[13px] text-ink-muted">
          You can add or remove fields and change the rules before you approve.
          {canUndo && (
            <button type="button" disabled={busy} onClick={() => onEdit({ op: "undo" })} className={`ml-3 ${small} underline`}>
              Undo last change
            </button>
          )}
        </p>
      )}
      {tables.map((table) => (
        <div key={table.name}>
          <p className="text-[15px] font-medium text-ink">
            {table.label} <span className="text-[13px] font-normal text-ink-faint">· {ROLE_WORDS[table.role]}</span>
          </p>
          <ul className="mt-2 space-y-1.5">
            {table.fields.map((f) => (
              <li key={f.name} className="flex flex-wrap items-baseline gap-x-3 text-[14px] text-ink">
                <span>{f.label}</span>
                <span className="text-[12px] text-ink-faint">
                  {f.kind}{f.options.length > 0 && `: ${f.options.join(", ")}`}
                  {f.required ? " · required" : " · optional"}{f.personal && " · personal"}{f.who && ` · ${f.who}`}
                </span>
                {editable && f.can_toggle_required && (
                  <button type="button" disabled={busy} className={small}
                          onClick={() => onEdit({ op: "set_required", entity: table.name, field: f.name, required: !f.required })}>
                    {f.required ? "Make optional" : "Make required"}
                  </button>
                )}
                {editable && f.removable && (
                  <button type="button" disabled={busy} className={small}
                          onClick={() => onEdit({ op: "remove_field", entity: table.name, field: f.name })}>
                    Remove
                  </button>
                )}
                {!readOnly && f.why_fixed && (
                  <span className="text-[12px] text-ink-faint" title={`Stays because it is ${f.why_fixed}`}>
                    (stays: {f.why_fixed})
                  </span>
                )}
              </li>
            ))}
          </ul>
          {table.rules.length > 0 && (
            <ul className="mt-3 space-y-1.5">
              {table.rules.map((r) => (
                <li key={r.rule_id} className="flex flex-wrap items-center gap-x-2 text-[14px]">
                  {editable && r.can_toggle ? (
                    <label className="flex items-center gap-2 text-ink">
                      <input type="checkbox" checked={r.enabled} disabled={busy} aria-label={`Rule: ${r.label}`}
                             onChange={(e) => onEdit({ op: "toggle_rule", entity: table.name, rule_id: r.rule_id, enabled: e.target.checked })} />
                      <span className={r.enabled ? "" : "text-ink-faint line-through"}>{r.label}</span>
                    </label>
                  ) : (
                    <span className={r.enabled ? "text-ink" : "text-ink-faint line-through"}>
                      <span aria-hidden="true">{r.enabled ? "✓ " : "· "}</span>{r.label}
                      {r.locked && !readOnly && <span className="text-[12px] text-ink-faint"> (your answer)</span>}
                    </span>
                  )}
                  {editable && r.enabled && r.number && <RuleNumber table={table} rule={r} busy={busy} onEdit={onEdit} />}
                </li>
              ))}
            </ul>
          )}
          {editable && table.can_add_field && (adding === table.name ? (
            <AddField table={table} types={types} busy={busy} onEdit={onEdit} onClose={() => setAdding(null)} />
          ) : (
            <button type="button" disabled={busy} onClick={() => setAdding(table.name)} className={`mt-2 ${small}`}>
              + Add a field
            </button>
          ))}
          {editable && table.can_add_rule && (ruling === table.name ? (
            <AddRule table={table} tables={tables} busy={busy} onEdit={onEdit} onClose={() => setRuling(null)} />
          ) : (
            <button type="button" disabled={busy} onClick={() => setRuling(table.name)} className={`mt-2 ml-4 ${small}`}>
              + Add a rule
            </button>
          ))}
        </div>
      ))}
      {!readOnly && editsLeft === 0 && (
        <p className="text-[13px] text-ink-faint">No more data changes can be made. Undo one, or approve the plan.</p>
      )}
    </div>
  );
}
