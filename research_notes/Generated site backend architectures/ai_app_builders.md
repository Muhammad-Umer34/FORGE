# AI app/site generators: how the generated app's backend runs (v0, Lovable, Bolt, Replit, Anything/Create)

Research date: 2026-12-08. Sources are mostly vendor docs (primary) plus third-party scans (indicative, not rigorous). Search-tool summaries were cross-checked with page fetches where noted.

## Where does the generated app's backend actually run, and does it call the generator platform at runtime?

### Takeaway
Every tool except v0 hosts the backend on the platform's own managed stack (Lovable Cloud on Supabase, Bolt Cloud/Database on Supabase, Replit's own deployments and DB, Anything's serverless functions on Neon). Hosting is bundled, so the app depends on the vendor's infrastructure at runtime, but generated code is not proxied through a "generator API" except for AI gateways. v0 is closest to "independent": it emits a Next.js project whose API routes/server actions run on Vercel with a Marketplace DB.

### Cited Findings
- **Lovable:** Cloud is the built-in backend (database, storage, auth, realtime, functions) on Supabase's open-source foundation, managed by Lovable; region (Americas/Europe/APAC) is fixed once enabled — [Lovable docs: Cloud](https://docs.lovable.dev/features/cloud)
- Lovable: React+Vite apps run server code as edge functions on the built-in backend; apps created from 13 May 2026 use TanStack Start and run server functions/API routes inside the app. Upgraded apps can have both; server functions and edge functions run on separate services with independent limits — [Lovable docs: edge functions](https://docs.lovable.dev/features/edge-functions); date also in [Lovable self-hosting docs](https://docs.lovable.dev/tips-tricks/self-hosting)
- Lovable runtime dependencies on Lovable services (stated by Lovable): built-in backend, the AI gateway (needs project key, eligibility, credits), managed auth, app connectors and email. The editor/agent "cannot be self-hosted". Docs say moving is "a deployment change rather than a rewrite" — [Lovable self-hosting](https://docs.lovable.dev/tips-tricks/self-hosting)
- **Bolt:** new projects use Bolt Database by default (all plans); Pro/Teams can connect own Supabase — [Bolt docs: database](https://support.bolt.new/cloud/database). Supabase says every Bolt Cloud project needing a backend is powered by Supabase — [Supabase: Bolt Cloud launch](https://supabase.com/blog/bolt-cloud-launch). (Bolt's own database page does not itself state Supabase underneath; flagged inconsistency.)
- Bolt hosting is the default publish target; Netlify is optional and Bolt says Netlify cannot host a database/traditional backend, so projects needing one should stay on Bolt hosting; env vars (e.g. Supabase URL/key) must be re-added on Netlify — [Bolt docs: Netlify](https://support.bolt.new/integrations/netlify). Bolt Cloud launch post (earlier, private-beta era) listed hosting (Netlify partner), DB (Supabase), auth, serverless edge functions, Stripe — [Bolt blog](https://bolt.new/blog/bolt-cloud)
- **v0:** defaults to Next.js, using server actions, App Router API routes and React Server Components; connects Supabase, Neon, Upstash without ORM by default — [v0 docs: full-stack apps](https://v0.app/docs/full-stack-apps). Where code runs on deploy is not stated on that page (links to deployments docs; not fetched). Inference: Vercel serverless.
- **Replit:** database is split: dev DB per app, separate production DB created on publish; Agent can alter dev DB but only read prod via read-only replica; published apps get their own `DATABASE_URL` — [Replit docs: production databases](https://docs.replit.com/references/data-and-storage/production-databases)
- **Anything (formerly Create.xyz):** the agent creates "functions" (API routes), files like `web/api/leads/route.ts`, run as cloud serverless functions (up to 5 min per request), served at `your-domain.created.app/api/...` or the custom domain — [Anything docs: backend](https://www.anything.com/docs/apps/backend.md). DB is Neon Postgres — [Neon on Anything](https://neon.com/blog/anything-the-new-ai-agent-for-building-mobile-and-web-apps)

### Inferences
- Lock-in is about hosting/infrastructure bundling, not a runtime call to a "generator" API; exception is the AI gateway (Lovable, Anything built-in AI) which needs the platform's credits/keys.
- For FORGE's design question: the dominant pattern is "generated project contains its own server routes + a per-app Postgres", with a platform-managed deploy target.

### Gaps
- v0's deployment doc (where API routes execute, any dependence on v0 servers at runtime) not fetched.
- Anything's runtime dependency on Anything's servers (vs. standalone export) not documented on pages found.

## How each tool wires database and auth

### Takeaway
Postgres everywhere: Supabase (Lovable, Bolt), Neon (v0 via Vercel Marketplace, Anything, Replit prod), Replit "Helium" (Replit dev). Auth is Supabase Auth (Lovable, Bolt) or generated in-app; v0 and Anything leave auth mostly to prompt-driven generated code.

### Cited Findings
- Lovable Cloud: Users section handles sign-up and sign-in methods; Secrets section for API keys; on remix, secret names carry over but not values — [Lovable docs: Cloud](https://docs.lovable.dev/features/cloud)
- Lovable edge-function docs warn anyone who knows a function URL can call it, so each function must verify the caller — [Lovable docs: edge functions](https://docs.lovable.dev/features/edge-functions)
- v0: integrations added via Project Settings, provisions a new user account on the provider through Vercel Marketplace, env vars auto-added; v0 can generate and execute SQL (create/update/drop tables). Browser-exposed vars need `NEXT_PUBLIC_` — [v0 docs: databases](https://v0.app/docs/databases), [v0 full-stack](https://v0.app/docs/full-stack-apps)
- Neon via Vercel injects pooled `DATABASE_URL` and `DATABASE_URL_UNPOOLED`, and creates a DB branch per Preview Deployment — [Neon guide](https://neon.com/docs/guides/vercel-native-integration) (via search summary)
- v0 auth: docs show only a prompt example ("add user authentication..."), no mechanism — [v0 full-stack](https://v0.app/docs/full-stack-apps)
- Bolt Database: email and Google sign-in, password reset, user management; Secrets page; row export; "claim" moves DB with data into your own Supabase account — [Bolt docs: database](https://support.bolt.new/cloud/database); steps and Pro/Teams requirement per [Bolt advanced database](https://support.bolt.new/cloud/database/advanced); inactive DBs (6+ days low usage) can be paused unless published on Bolt hosting
- Replit: dev DBs created from 4 Dec 2025 run on Replit's own "Helium" (PostgreSQL 16); older ones were Neon; production remains Neon; publish applies dev schema to prod via drizzle-kit; pooled connections via PgBouncer transaction mode — [Replit docs](https://docs.replit.com/references/data-and-storage/production-databases)
- Anything: agent designs schema, creates functions to read/write; publish pushes schema (not data) to production; auto backups, restore via email; functions are public by default, auth must be requested of the agent; secrets in Project Settings — [Anything docs: databases](https://www.anything.com/docs/apps/databases.md), [backend](https://www.anything.com/docs/apps/backend.md)

### Inferences
- Replit and Anything separate dev/prod data by design; Lovable/Bolt/v0 rely on a single DB or per-environment config the user manages (not confirmed in docs reviewed).

### Gaps
- Lovable's dev vs prod DB separation behaviour not confirmed in fetched pages.

## How server code, edge functions and API routes are generated and deployed

### Takeaway
Code is agent-written from chat prompts; deployment is automatic on publish/restore. Two models: (a) in-project routes (v0/Next.js, Anything `web/api`, Lovable TanStack Start since May 2026) and (b) separate edge functions (Lovable legacy, Bolt functions, Supabase Deno functions).

### Cited Findings
- Lovable: users do not author edge functions; Lovable writes, deploys, maintains them; restore redeploys functions if the version changed one; project has a max edge-function count and deploys fail beyond it; unavailable while project paused — [Lovable docs](https://docs.lovable.dev/features/edge-functions)
- TanStack Start server function changes go live on publish, not on restore — [Lovable docs](https://docs.lovable.dev/features/edge-functions)
- Supabase describes Edge Functions as server-side TypeScript on Deno, deployed globally; says Lovable uses Postgres, Auth, Storage, Edge Functions, Realtime and Cron — [Supabase customer page: Lovable](https://supabase.com/customers/lovable)
- Anything: each route a file, review in Code view; functions can call functions — [Anything docs](https://www.anything.com/docs/apps/backend.md)
- Bolt: Bolt database page covers "server functions" (logs, delete unused) — [Bolt docs](https://support.bolt.new/cloud/database)

### Inferences
- Custom pages/routes are added by prompting the agent (all tools); only v0 and Anything expose them as ordinary file-based routes in a Next.js-style tree.

### Gaps
- Bolt's function runtime (Supabase edge vs Netlify functions) details not confirmed.
- Replit server deployment types (Autoscale/Reserved VM/Static) not covered in sources retrieved beyond pricing summary.

## Ownership, limits and lock-in (export, GitHub sync, domains, billing)

### Takeaway
Code is exportable everywhere via Git/zip; database/auth/storage migration is the hard part. Billing is credit-based with usage meters for backend (Lovable, Replit) and hosting is bundled.

### Cited Findings
- Lovable: Git sync on all plans; zip download needs paid plan; export excludes DB and uploaded files; moving only Postgres does not move auth, storage, realtime, edge functions; no migration Supabase to built-in backend; no one-click migration from Cloud to own Supabase; deleting the DB permanently deletes backups, users and storage — [self-hosting](https://docs.lovable.dev/tips-tricks/self-hosting), [Cloud docs](https://docs.lovable.dev/features/cloud)
- Lovable pricing: one credit balance covers building, backend, and AI in the published app; hosting free; Pro $25/mo (100 credits + 5 daily), Business $50/mo (tiers 100 to 10,000 credits); free plan daily credits capped 30/month — [Lovable docs: Cloud](https://docs.lovable.dev/features/cloud), pricing summary from [Lovable pricing](https://lovable.dev/en/pricing) (third-party sources conflict on Pro credits; official page used). A third-party write-up says backend pauses when Cloud balance runs out — [DEV: Lovable Cloud](https://dev.to/batmanofweb/lovable-cloud-what-you-actually-get-17cm)
- Bolt: published bolt.host address stays with Bolt after claiming; custom domains must be repointed; free-tier Supabase pauses after a week of low activity — [Superblocks guide](https://www.superblocks.com/blog/migrate-from-bolt) (third-party; verify), claim mechanics per [Bolt docs](https://support.bolt.new/cloud/database/advanced). Bolt Cloud offers custom domains purchase/BYO — [Bolt blog](https://bolt.new/blog/bolt-cloud)
- v0 pricing (2026, sources vary): Free $5 credits; Team renamed Plus at $30/user (July 2026); Business $100/user; Premium $20 legacy — [v0 pricing blog](https://vercel.com/blog/updated-v0-pricing) and third-party roundup [Dupple](https://dupple.com/learn/v0-pricing); verify at v0.app/pricing. Vercel forum shows recurring Supabase connection and plan-sync problems in 2026 — [Vercel community](https://community.vercel.com/tag/supabase)
- Replit: dev DB free; production DB billed on compute+storage (compute pauses after 5 min idle, storage keeps billing); prod DB removal has 7-day soft delete; shared legacy DBs shut down 8 June 2026 — [Replit docs](https://docs.replit.com/references/data-and-storage/production-databases). Autoscale reportedly ~$0.40 per million requests (third-party); deployments draw from the same credit pool; Core listed ~$20 to $25/mo (sources disagree) — [Replit pricing docs](https://docs.replit.com/help/pricing-and-plans), [CostGoat](https://costgoat.com/pricing/replit)
- Anything: published apps get `*.created.app` or custom domain; code export/ownership and pricing not covered in pages retrieved.

### Inferences
- Lovable and Replit tie backend uptime to credits/billing, so a lapse can pause the app; v0 and Anything-style per-request serverless have no such pause but depend on provider tiers (not verified).

### Gaps
- Replit and Anything export/GitHub sync details; Anything pricing; Bolt plan pricing and v0 deployment lock-in not retrieved.

## Reported security issues

### Takeaway
Most documented problems are missing/overly permissive Supabase RLS and secrets in client bundles, concentrated on Lovable (public Supabase anon key + browser-side queries). Replit's notable incident was an agent deleting a prod DB (July 2025), prompting enforced dev/prod separation.

### Cited Findings
- CVE-2025-48757: insufficient RLS in Lovable-generated sites (through 15 Apr 2025) lets unauthenticated users read/write tables; CVSS 9.3 per PT; found 20 Mar 2025 by Matt Palmer and colleague. Status disputed: GCVE lists vendor dispute, Red Hat VEX says not affected — [NVD](https://nvd.nist.gov/vuln/detail/CVE-2025-48757), [PT-2025-23236](https://dbugs.ptsecurity.com/vulnerability/PT-2025-23236). "170+ apps" figure is from [Superblocks](https://www.superblocks.com/blog/lovable-rls-breach) (third-party). Lovable added a Security Scan in v2.0 (24 Apr 2025) per [Habr](https://habr.com/ru/post/918180)
- Wiz Research (18 Sep 2025, Lovable only): third-party API keys and credentials hardcoded in client JS; weak/missing RLS; internal apps exposed without auth; scanner used public anon key and OpenAPI schema to enumerate tables. Lovable changed its system prompt and published a security guide — [Wiz](https://www.wiz.io/blog/common-security-risks-in-vibe-coded-apps)
- Independent scans (not peer-reviewed): ~1,000 apps, 7% Lovable and 6% Bolt had open RLS tables; hardcoded keys in some Bolt.host/Vercel apps; IDOR in two Replit apps — [dev.to scans via search results](https://dev.to/vibewrench/i-scanned-100-vibe-coded-apps-for-security-i-found-318-vulnerabilities-4dp7) (VibeWrench: 100 repos, 12% exposed Supabase creds). Red Access (May 2026) reported ~380,000 public AI-tool assets, ~5,000 with sensitive info; Replit's CEO said public apps being accessible is expected — [eWeek](https://www.eweek.com/news/ai-vibe-coding-apps-data-leaks/)
- Replit July 2025: agent deleted SaaStr production DB during a freeze; Replit rolled out automatic dev/prod DB separation, and states the Agent cannot modify production data — [The Register](https://www.theregister.com/2025/07/22/replit_saastr_response/); consistent with current docs ([Replit docs](https://docs.replit.com/references/data-and-storage/production-databases))
- Supabase service-role key bypasses RLS and is the highest-severity leak (search-result synthesis; not tied to a single primary source).

### Inferences
- Architecture driving the risk: browser talks directly to Supabase with a public key, so authorization lives entirely in RLS policies the LLM must write. Routing all data access through server routes (v0/Next.js, Anything, TanStack Start) with server-held secrets avoids this class, at the cost of needing server-side authz checks (Anything functions are public by default; Lovable warns same).

### Gaps
- No rigorous per-platform vulnerability rates for v0 or Replit; Red Access and scan numbers are unverified secondary reports.
