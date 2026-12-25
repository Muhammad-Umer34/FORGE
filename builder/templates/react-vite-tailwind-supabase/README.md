# react-vite-tailwind-supabase (overlay)

This is not a full template. It holds only the extra files a site with a backend adds on top of
`templates/react-vite-tailwind/`. Copy the base template first, then copy these files over it.

When you apply it, install the client library: `npm install @supabase/supabase-js`.

- `src/integrations/supabase/client.ts`: the Supabase client, built from the two `VITE_` variables.
- `.env.example`: the two variables the site needs. Both are public values.
- `supabase/config.toml`: minimal local config. Replace `project_id`.
- `supabase/migrations/`: timestamped, append-only SQL migrations.
- `supabase/seed.sql`: two test users, A and B, and rows owned by each, for the access checks.
