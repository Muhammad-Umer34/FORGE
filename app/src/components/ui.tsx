"use client";

import { CircleAlert, Loader2 } from "lucide-react";
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";

const BUTTON_STYLES = {
  primary: "bg-ember text-white enabled:hover:bg-ember-dark",
  secondary: "border border-edge bg-white text-ink enabled:hover:bg-paper",
  danger: "bg-bad text-white enabled:hover:opacity-90",
};
const BUTTON = "inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4.5 font-semibold transition-colors";
/** The same looks for a link that should read as a button. */
export const LINK_BUTTON = `${BUTTON} border border-edge bg-white text-ink hover:bg-paper`;
export const LINK_BUTTON_PRIMARY = `${BUTTON} bg-ember text-white hover:bg-ember-dark`;

export function Logo({ large = false }: { large?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-2.5 font-bold tracking-tight ${large ? "text-2xl" : "text-xl"}`}>
      <svg aria-hidden viewBox="0 0 22 22" className={`fill-ember ${large ? "size-7" : "size-6"}`}>
        <path d="M2 3h18v6H9v3h8v5H9v3H2z" />
      </svg>
      Forge
    </span>
  );
}

export function Button({
  variant = "secondary",
  busy = false,
  className = "",
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof BUTTON_STYLES; busy?: boolean }) {
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || busy}
      className={`${BUTTON} disabled:cursor-not-allowed disabled:opacity-50 ${BUTTON_STYLES[variant]} ${className}`}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return <Loader2 aria-hidden className={`size-4 shrink-0 animate-spin ${className}`} />;
}

/** An error and, when possible, the one thing to do about it. */
export function ErrorNote({ children, action }: { children: ReactNode; action?: ReactNode }) {
  if (!children) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-lg border border-bad/30 bg-bad-soft px-3 py-2.5 text-bad">
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
      {action}
    </div>
  );
}

export function PageMessage({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <div className="flex max-w-md flex-col items-center gap-4 text-center">{children}</div>
    </div>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-muted">
      <Spinner /> {label}
    </p>
  );
}

/** A small set of either/or buttons, such as tabs or device sizes. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  className = "",
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div role="group" aria-label={label} className={`inline-flex rounded-lg border border-edge bg-white p-0.5 ${className}`}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
          className={`min-h-10 flex-1 rounded-md px-3.5 text-sm font-semibold transition-colors ${
            option.value === value ? "bg-ink text-white" : "text-muted hover:text-ink"
          }`}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  cancelLabel,
  form,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  cancelLabel: string;
  /** The id of a form in the dialog: the confirm button sends that form, and its onSubmit does the work. */
  form?: string;
  onConfirm?: () => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  // The native dialog gives us the focus trap, Esc to close and the backdrop.
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={onCancel}
      className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-xl border border-line bg-white p-6 text-ink backdrop:bg-ink/40"
    >
      <h2 id={titleId} className="text-lg font-semibold">
        {title}
      </h2>
      <div className="mt-2 text-muted">{children}</div>
      <div className="mt-6 flex flex-wrap justify-end gap-3">
        <Button autoFocus onClick={onCancel}>
          {cancelLabel}
        </Button>
        <Button variant="danger" type={form ? "submit" : "button"} form={form} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </div>
    </dialog>
  );
}
