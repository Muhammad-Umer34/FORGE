import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

// Embeds a model-written part may show in an <iframe> (D-401). The same list is DEFAULT_EMBEDS in
// agents/frontend_generator/code_scan.py; tests/test_code_scan.py keeps the two equal.
export const EMBED_PREFIXES = [
  "https://www.youtube.com/embed/",
  "https://www.youtube-nocookie.com/embed/",
  "https://player.vimeo.com/video/",
  "https://www.google.com/maps/embed",
]

/** The URL when it is an allowed embed, else "" (the frame then stays empty). */
export function safeEmbed(url: string | undefined | null): string {
  const value = (url ?? "").trim()
  return EMBED_PREFIXES.some((prefix) => value.startsWith(prefix)) ? value : ""
}
