# Forge studio

The web studio for Forge: sign in, describe a site, answer the planner's questions, approve the plan, watch the build, preview it, ask for changes and download the result.

## Run it

```bash
cp .env.example .env.local   # where the Forge API lives (default http://localhost:8000)
npm install
npm run dev                  # http://localhost:3000
```

The API must allow this origin with credentials (the sign-in is a cookie on the API's origin).

## Checks

```bash
npm run lint
npx tsc --noEmit
npm test
npm run build
```

## Layout

- `src/app` - the pages: `/` (home), `/projects/[id]` (the studio), `/login`, `/register`, `/confirm`, `/forgot` and `/reset`
- `src/components` - one file per piece of the screen
- `src/lib/api.ts` - the only place that talks to the API
- `src/lib/useRunStream.ts` - follows a build live
- `src/lib/runs.ts` - works out the progress steps from the activity
- `src/__tests__` - Vitest tests
