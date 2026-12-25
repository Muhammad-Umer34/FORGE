import type { LabelHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

// htmlFor is required so every label is tied to its form control.
export type LabelProps = LabelHTMLAttributes<HTMLLabelElement> & { htmlFor: string };

export function Label({ className, ...props }: LabelProps) {
  return <label className={cn("text-sm leading-none font-medium", className)} {...props} />;
}
