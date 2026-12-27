import { useId, type InputHTMLAttributes, type ReactNode } from "react";
import { Logo } from "./ui";

/** The frame every account screen shares. */
export function AuthCard({
  title,
  lead,
  foot,
  children,
}: {
  title: string;
  lead: ReactNode;
  foot?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-7 bg-paper px-5 py-12">
      <Logo large />
      <main className="card flex w-full max-w-[440px] flex-col gap-5 p-6 sm:p-8">
        <div>
          <h1 className="text-[26px] leading-tight font-bold tracking-tight">{title}</h1>
          <p className="mt-1.5 text-muted [overflow-wrap:anywhere]">{lead}</p>
        </div>
        {children}
      </main>
      {foot && <p className="text-center text-muted">{foot}</p>}
    </div>
  );
}

export function Field({
  label,
  hint,
  beside,
  ...input
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; beside?: ReactNode }) {
  const id = useId();
  return (
    <div>
      <div className="mb-1.5 flex justify-between gap-3">
        <label htmlFor={id} className="font-semibold">
          {label}
        </label>
        {beside}
      </div>
      <input id={id} required className="field" aria-describedby={hint ? `${id}-hint` : undefined} {...input} />
      {hint && (
        <p id={`${id}-hint`} className="hint mt-1.5">
          {hint}
        </p>
      )}
    </div>
  );
}
