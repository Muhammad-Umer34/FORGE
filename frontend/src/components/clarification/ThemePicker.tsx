// D:\FYP\FORGE-1\frontend\src\components\clarification\ThemePicker.tsx
"use client";

import { useEffect, useState } from "react";
import { ThemeCard } from "@/types/request";

/** Load each theme's Google Fonts once, so the preview shows the real typefaces. */
function useGoogleFonts(families: string[]) {
  const key = [...new Set(families)].sort().join("|");
  useEffect(() => {
    key.split("|").filter(Boolean).forEach((family) => {
      const id = `gf-${family.replace(/\s+/g, "-").toLowerCase()}`;
      if (document.getElementById(id)) return;
      const link = document.createElement("link");
      link.id = id;
      link.rel = "stylesheet";
      link.href = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(family).replace(/%20/g, "+")}&display=swap`;
      document.head.appendChild(link);
    });
  }, [key]);
}

interface ThemePickerProps {
  themes: ThemeCard[];
  selected: string;
  onSelect: (id: string) => void;
  disabled: boolean;
  businessType?: string | null;
}

/** The preview sentence in the owner's trade; anything unknown keeps the plain wording. */
const PREVIEW_WORDS: [RegExp, [string, string]][] = [
  [/restaurant|cafe|café|bistro|diner|bakery|caterer|food/i, ["Fresh from our kitchen", "Order now"]],
  [/salon|barber|spa|beauty/i, ["Look and feel your best", "Book a visit"]],
  [/clinic|dental|doctor|medical/i, ["Care you can trust", "Book a visit"]],
  [/gym|fitness|yoga/i, ["Train with us", "Join today"]],
  [/florist|flower|shop|store/i, ["Beautiful things, made for you", "Shop now"]],
];

function previewWords(businessType?: string | null): [string, string] {
  return PREVIEW_WORDS.find(([pattern]) => businessType && pattern.test(businessType))?.[1] ?? ["Welcome to our site", "Contact us"];
}

export function ThemePicker({ themes, selected, onSelect, disabled, businessType }: ThemePickerProps) {
  const [headline, button] = previewWords(businessType);
  useGoogleFonts(themes.flatMap((t) => [t.fonts.heading, t.fonts.body]));
  // Once a logo, screenshot or website is used, its theme is the one main card; the suggestions wait behind a button.
  const source = themes.find((t) => t.extracted);
  const [openFor, setOpenFor] = useState<string | null>(null);
  const locked = !!source && openFor !== source.id;

  const card = (theme: ThemeCard, dimmed: boolean) => {
        const on = theme.id === selected;
        const s = theme.swatch[theme.default_mode];
        // Theme values are data from the API, so they are passed as CSS variables, not hardcoded classes.
        const vars = {
          "--t-bg": s.background,
          "--t-card": s.card,
          "--t-fg": s.foreground,
          "--t-muted": s.muted,
          "--t-primary": s.primary,
          "--t-on-primary": s["primary-foreground"],
          "--t-accent": s.accent,
          "--t-radius": theme.radius,
          "--t-heading": `"${theme.fonts.heading}", serif`,
          "--t-body": `"${theme.fonts.body}", sans-serif`,
        } as React.CSSProperties;
        return (
          <button
            key={theme.id}
            type="button"
            role="radio"
            aria-checked={on}
            aria-label={`${theme.label}. ${theme.reason}. Fonts: ${theme.fonts.heading} and ${theme.fonts.body}.`}
            disabled={disabled || dimmed}
            onClick={() => onSelect(theme.id)}
            className={`group rounded-xl border p-2 text-left transition-all duration-200 active:scale-[0.99] ${
              on ? "border-ember ring-2 ring-ember/30" : "border-line hover:border-ink-faint"
            } ${dimmed ? "opacity-40 grayscale" : ""}`}
          >
            <span
              aria-hidden="true"
              style={vars}
              className="block overflow-hidden rounded-lg bg-[var(--t-bg)] p-3.5 [font-family:var(--t-body)]"
            >
              <span className="block text-[17px] leading-tight text-[var(--t-fg)] [font-family:var(--t-heading)]">
                {headline}
              </span>
              <span className="mt-1.5 block h-1.5 w-4/5 rounded-full bg-[var(--t-muted)]" />
              <span className="mt-1 block h-1.5 w-3/5 rounded-full bg-[var(--t-muted)]" />
              <span className="mt-3 flex items-center gap-2">
                <span className="rounded-[var(--t-radius)] bg-[var(--t-primary)] px-2.5 py-1 text-[11px] font-medium text-[var(--t-on-primary)]">
                  {button}
                </span>
                <span className="h-5 w-5 rounded-[var(--t-radius)] bg-[var(--t-accent)]" />
                <span className="h-5 flex-1 rounded-[var(--t-radius)] bg-[var(--t-card)]" />
              </span>
            </span>
            <span className="mt-2.5 flex items-start justify-between gap-2 px-1">
              <span>
                <span className="block text-[15px] font-medium text-ink">{theme.label}</span>
                <span className="block text-[12px] text-ink-muted">{theme.reason}</span>
                <span className="mt-0.5 block text-[12px] text-ink-faint">
                  {theme.fonts.heading === theme.fonts.body ? theme.fonts.heading : `${theme.fonts.heading} + ${theme.fonts.body}`}
                </span>
              </span>
              <span className="flex flex-col items-end gap-0.5">
                {on && <span className="mt-0.5 text-[12px] font-medium text-ember-strong">Selected</span>}
                {theme.default_mode === "dark" && <span className="text-[11px] text-ink-faint">Dark</span>}
              </span>
            </span>
          </button>
        );
  };

  if (!source) {
    return (
      <div role="radiogroup" aria-label="Look and feel" className="grid gap-3 sm:grid-cols-3">
        {themes.map((theme) => card(theme, false))}
      </div>
    );
  }
  const x = source.extracted!;
  const others = themes.filter((t) => t.id !== source.id);
  return (
    <div role="radiogroup" aria-label="Look and feel" className="space-y-3">
      <div className="max-w-md">{card(source, false)}</div>
      <div className="rounded-lg border border-line bg-surface px-4 py-3 text-[13px] text-ink-muted">
        <p className="font-medium text-ink">{x.title}</p>
        <ul className="mt-2 flex flex-wrap gap-3" aria-label="Colours taken">
          {x.colours.map((c) => (
            <li key={c.hex} className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-5 w-5 rounded border border-line" style={{ background: c.hex }} />
              {c.label}: <span className="font-mono text-ink">{c.hex}</span>
            </li>
          ))}
        </ul>
        {x.colour_note && <p className="mt-1">{x.colour_note}</p>}
        <p className="mt-2">
          Font: <span className="text-ink">{x.fonts.heading === x.fonts.body ? x.fonts.heading : `${x.fonts.heading} + ${x.fonts.body}`}</span>
          {x.font_exact ? " (exact)" : ""}. {x.font_reason}.
        </p>
        <p className="mt-1">Corners: {x.corners}. Mode: {x.mode}.</p>
      </div>
      <div className={`grid gap-3 sm:grid-cols-2 ${locked ? "pointer-events-none" : ""}`} aria-label="Our suggestions">
        {others.map((theme) => card(theme, locked))}
      </div>
      {locked && (
        <button type="button" disabled={disabled} onClick={() => setOpenFor(source.id)}
                className="text-[13px] font-medium text-ember-strong underline-offset-2 hover:underline disabled:opacity-40">
          Use our suggestions instead
        </button>
      )}
    </div>
  );
}
