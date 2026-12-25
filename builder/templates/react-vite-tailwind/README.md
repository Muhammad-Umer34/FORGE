# react-vite-tailwind

The starting point for every site FORGE generates: React, Vite, TypeScript and
Tailwind CSS v4, with a few ready-made UI components in `src/components/ui/`.
The Builder agent copies this folder into a sandbox and edits it.

## Scripts

| Command             | What it does                                  |
| ------------------- | --------------------------------------------- |
| `npm run dev`       | Starts the dev server on port 5173            |
| `npm run typecheck` | Checks all of `src/` with TypeScript          |
| `npm run build`     | Builds the site into `dist/`                  |
| `npm run preview`   | Serves the built site                         |

## Where things are

- `src/pages/` - pages. `Home.tsx` is a placeholder to replace.
- `src/App.tsx` - routes. Add a `<Route>` for each new page.
- `src/components/ui/` - Button, Card, Input, Textarea, Label, Badge.
- `src/index.css` - design tokens (colours, radius, font) under `@theme`.
- Import from `src/` with the `@/` alias, for example `@/components/ui/button`.

## Files the Builder agent must not change

- `package.json` and `package-lock.json` (only through `npm install <pkg>`)
- `vite.config.ts`
- `tsconfig.json`
- `src/main.tsx`
- `src/lib/utils.ts`
- `src/vite-env.d.ts`

## Docker

From the repo root:

```
docker build -t forge-site templates/react-vite-tailwind
docker run --rm -p 5173:5173 forge-site
```

The container runs the dev server as the unprivileged `node` user.
