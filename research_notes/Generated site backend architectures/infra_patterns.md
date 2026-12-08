# Infrastructure patterns for platforms hosting many customer sites, each with its own backend

Research date: 2026-12-08. Prices are USD list prices as fetched from vendor pages on that date; pages are vendor-authored (marketing-adjacent for provisioning-time claims). Page last-modified dates noted where the page exposed them.

## Q1. Per-pattern comparison: isolation, provisioning, cost at idle/small scale, ops burden, security risks

### Takeaway
Per-tenant data stores that scale to zero and bill idle as storage only (Turso, D1, Neon free/Launch projects) are cheap enough for thousands of tiny tenants. Supabase project-per-tenant is the expensive outlier (dedicated Postgres per project, no scale-to-zero on paid). Shared-DB RLS is cheapest and simplest to provision but moves isolation risk onto policy correctness, which has a documented mass-failure case (Lovable).

### Cited Findings

**Neon (project-per-tenant Postgres)**
- Neon recommends one project per tenant (user/app/agent) for data and resource isolation; projects are created via API, provisioning "near-instant (typically under 1 second)"; first connection after idle adds "a few hundred milliseconds" (vendor claim). Recommends creating projects async at signup and storing connection strings. — [Neon AI agent guide](https://neon.com/docs/guides/ai-agent-integration)
- Plans (neon.com/pricing, fetched 2026-12-08): Free $0, 100 projects, 100 CU-hours/project, 1 GB/project (20 GB account total), scale-to-zero after 5 min, cannot be disabled. Launch pay-as-you-go: 100 projects, $0.106/CU-hour, $0.35/GB-month. Scale: 1,000 projects (more on request), $0.222/CU-hour. Suspended compute costs nothing. Free-tier project that exhausts compute/egress is suspended individually. Neon quotes ~$15/month on Launch for a 1 GB intermittent-load Postgres. — [Neon pricing](https://neon.com/pricing)
- Neon's agent guide says Free-organization projects are sponsored (no charge to the platform) and paid orgs have no stated project count limit; branches per project: 10 free / up to 1,000 paid (conflicts with pricing page "up to 5,000" for paid; page-to-page inconsistency). No numeric API rate limits published; higher limits for "Agent plan" participants on request. — [Neon AI agent guide](https://neon.com/docs/guides/ai-agent-integration); [Neon pricing](https://neon.com/pricing)
- Secondary search summary: paid projects don't auto-pause on some configs, so ~$10/month compute per tenant was suggested; conflicts with pricing page where Launch scale-to-zero "can be disabled" (i.e., default is on). Treat the $10 figure as unverified. — [Neon FAQ results via search](https://neon.com/faqs/postgres-services-saas-tenant-database-provisioning)

**Turso (database-per-tenant SQLite/libSQL)**
- Free: $0, 100 databases, 5 GB, 500M rows read, 10M rows written/month. Developer $4.99/mo: unlimited databases, 9 GB, 2.5B reads, 25M writes. Scaler $24.92/mo: 24 GB. Idle databases incur only storage cost; page implies database creation is nearly free; PITR/branching add no usage cost. Overage (Developer): $0.75/GB storage, $1/billion reads, $1/million writes. — [Turso pricing](https://turso.tech/pricing)

**Cloudflare D1**
- Workers Paid: up to 1,000,000 databases/account (first 100,000 included, then $0.10/db/month, billed even when empty); max 10 GB/db; 1 TB/account storage (raisable); 1,000 queries per Worker invocation. Free: 10 databases, 500 MB/db, 5 GB total, 50 queries/invocation. — [D1 limits](https://developers.cloudflare.com/d1/platform/limits/); [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)
- D1 pricing: 25B rows read and 50M rows written/month included, then $0.001/M reads and $1.00/M writes; 5 GB storage included then $0.75/GB-month. — [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)

**Supabase (project-per-tenant BaaS)**
- Each project runs its own dedicated Postgres server and is billed for that server's compute regardless of usage; "Each project you launch increases your monthly Compute costs." — [Supabase billing docs](https://supabase.com/docs/guides/platform/billing-on-supabase)
- Free: 2 active projects, paused after 1 week of inactivity. Pro from $25/month, first project included, additional projects from $10/month (Micro: 1 GB RAM, 60 direct / 200 pooler connections); $10/month compute credit covers one Micro. Paid projects are not paused for inactivity. Edge Functions: 500K invocations free, 2M on Pro, then $2/M. — [Supabase pricing](https://supabase.com/pricing)
- Platform exposes management tooling (projects, branches, edge function deploy via MCP/Management API) but I did not verify a project-creation API time; no published provisioning-time figure found.

**Firebase (BaaS)**
- Spark (no cost) / Blaze (pay-as-you-go, $300 credit for eligible users). Firestore free: 1 GiB stored, 10 GiB egress/month, 20K writes/day, 50K reads/day. Cloud Functions require Blaze (2M invocations/month free). Auth: 50K MAU free. — [Firebase pricing](https://firebase.google.com/pricing)

**PocketBase**
- Single-binary with embedded SQLite (WAL), scales "only on a single server, aka. vertical"; author claims 10,000+ realtime connections on a $4 Hetzner 2 vCPU/4 GB VPS; no builtin backup (points to Litestream); no plans for other DBs; version v0.43.0 shown, no maintenance/support promises. Multi-tenancy not covered. — [PocketBase FAQ](https://pocketbase.io/faq/)

**Appwrite**
- Free plan project freezes (console read-only) at resource limit; Pro continues with overage charges. Database: Serverless $0 monthly fee; Dedicated from $10/mo per database. Free/Pro prices and project limits not in fetched copy of page. — [Appwrite pricing](https://appwrite.io/pricing)

**Shared DB with RLS (Supabase/Postgres)**
- Supabase's own FAQ describes shared-schema: tenant_id on each table, Postgres RLS enforces on every query. — [Supabase multi-tenant FAQ](https://supabase.com/kb/faqs/database/multi-tenant-isolation)
- Security failure case: CVE-2025-48757 (CVSS 9.3): inadequate RLS in Lovable-generated sites through 2025-04-15 let unauthenticated attackers read/write arbitrary tables; researcher scan reportedly found 303 endpoints across 170 projects without proper RLS; exposure path was the public anon key plus missing RLS, not a leaked secret; Lovable and others say customers are responsible for RLS config; no full public post-mortem. — [NVD](https://nvd.nist.gov/vuln/detail/CVE-2025-48757); [Superblocks](https://www.superblocks.com/blog/lovable-rls-breach) (170-app figure from secondary sources, not verified against original)
- Practitioner guidance (community blogs, weaker): index columns used in policies, wrap auth functions in SELECT, ENABLE plus FORCE RLS so table owner doesn't bypass. — [Supabase RLS performance](https://supabase.com/docs/guides/database/postgres/row-level-security-performance); [AWS RLS guidance](https://docs.aws.amazon.com/prescriptive-guidance/latest/saas-multitenant-managed-postgresql/rls.html)

### Inferences
- Idle cost per tenant ranking (cheapest to costliest): shared-DB RLS (~$0 marginal) < Turso (storage only) < D1 (free below 100K DBs on paid plan, then $0.10) < Neon project (storage + compute only while awake; Free tier 100 projects, Launch/Scale pay-as-you-go) < Supabase paid project (~$10/mo each beyond the first).
- For a generator that produces thousands of sites, the Supabase free tier (2 projects, pauses after a week) is unusable; project-per-site on Pro scales linearly at about $10/site/month compute.
- Shared-DB RLS is the pattern with the highest blast radius if a generated policy is wrong, which matters when an LLM writes the policies (Lovable precedent).

### Gaps
- No verified measured provisioning latency for Turso, D1, Supabase (only Neon's vendor claim).
- Neon API rate limits and Turso/D1 database-creation API rate limits not published in pages fetched.
- Appwrite and PocketBase hosted multi-tenant costs not established.

## Q2. How platforms-for-platforms run customers' generated code safely

### Takeaway
Cloudflare Workers for Platforms (dispatch namespaces plus untrusted-mode V8 isolates plus outbound Workers) is the purpose-built option for running untrusted per-tenant code at scale. Vercel for Platforms offers two models (shared multi-tenant deployment vs. project-per-tenant) and relies on per-project isolation and optionally team-per-tenant. Deno Subhosting runs customer code in Deno Deploy isolates behind an API, but its host product is being sunset.

### Cited Findings
- **Workers for Platforms**: dispatch namespace holds all customer Workers; a "dynamic dispatch Worker" is the entry point, routes by hostname/path/header via `env.DISPATCHER.get("customer-a")`, can do auth, rate limiting before customer code; user Workers receive no traffic directly. User Workers run in untrusted mode by default (no shared cache, cannot read `request.cf`). Optional outbound Workers intercept `fetch()` from user Workers to block/allow/log egress. Bindings give access to KV, D1, R2. Custom limits: per-customer CPU time and subrequest caps enforced by the dispatch Worker. — [How WfP works](https://developers.cloudflare.com/cloudflare-for-platforms/workers-for-platforms/reference/how-workers-for-platforms-works/)
- V8 isolates: many isolates per runtime, each with isolated memory; isolates can be evicted for resource pressure or suspected sandbox escape; avoid mutable global state. — [How Workers works](https://developers.cloudflare.com/workers/reference/how-workers-works/)
- WfP limits: unlimited scripts per account; 8 tags per script; no Cache API (`caches.default`) for namespaced scripts; no gradual deployments (100% rollout); API rate limit 1,200 requests per 5 minutes per user/account token (429 after). Page modified 2026-11-17. — [WfP limits](https://developers.cloudflare.com/cloudflare-for-platforms/workers-for-platforms/platform/limits/)
- WfP pricing: $25/month base; 20M requests and 60M CPU-ms included (then $0.30/M requests, $0.02/M CPU-ms); 1,000 scripts included, then $0.02 per additional script/month; no duration charge. — [WfP pricing](https://developers.cloudflare.com/cloudflare-for-platforms/workers-for-platforms/platform/pricing/)
- **Vercel for Platforms** (docs updated 2026-09-03): Multi-tenant = one codebase/deployment serves every tenant (best for same functionality, different content/branding, website builders). Multi-project = one project and deployment per tenant for custom code/isolated infra (AI coding platforms, user-generated apps), created via Vercel SDK. Option to put each tenant in its own Vercel team (Organizations, child teams, separate budgets/usage). Automatic SSL for verified domains, programmatic domain API, `*.yourdomain.com` wildcard on all plans. — [Vercel for Platforms](https://vercel.com/docs/platforms)
- **Deno Subhosting**: described as extending a platform via Deno Deploy infrastructure and API; docs recommend one project per tenant if billing per usage; projects are free; v1 deployments under 1 GB; v1 rate 60 deploys/hour free, 300 builder; v1 API scheduled for shutdown 2026-07-20; v2 renames Project to App, Deployment to Revision, configurable memory up to 4 GB (v1 fixed 512 MB). — [Subhosting pricing/limits via search](https://docs.deno.com/subhosting/manual/pricing_and_limits/); [migration guide](https://docs.deno.com/subhosting/manual/api_migration_guide/)
- Deno pricing page states "Deno Deploy will be sunset in April 2027"; migration page gives no sunset date or replacement for Subhosting. Builder plan ($200/mo) is aimed at "Subhosting users and growing platforms". — [Deno pricing](https://deno.com/deploy/pricing)

### Inferences
- WfP is the only option reviewed with a first-class egress-control hook (outbound Workers) and per-tenant CPU caps; this addresses noisy neighbours and exfiltration by generated code.
- Deno Subhosting's future is unclear (sunset notice for Deploy; silent on Subhosting), so it is a risky dependency for a new build.

### Gaps
- Cloudflare's published security model (Spectre mitigations) was not fetched.
- Vercel's exact isolation guarantees for multi-project (e.g., compute sandboxing details) not extracted.
- Netlify not researched (no fetch made); Netlify has no dedicated platforms-for-platforms product that I verified.

## Q3. Real limits (projects per account, cold starts, request limits)

### Takeaway
Hard caps are most restrictive on BaaS free tiers and Vercel/Supabase project counts; Cloudflare's Workers and D1 limits are the highest (millions of databases, unlimited namespaced scripts).

### Cited Findings
- Cloudflare Workers (modified 2026-11-25): Free 10 ms CPU/request, 100 Workers, 50 subrequests, 100,000 requests/day. Paid: default 30 s CPU (max 5 min), 500 Workers, 10,000 subrequests (configurable up to 10M). 128 MB memory per isolate, 64 MiB script size, 1 s startup limit. No ms cold-start figure given; docs say isolate starts ~100x faster than Node in a container/VM and avoids VM-style cold starts. — [Workers limits](https://developers.cloudflare.com/workers/platform/limits/); [How Workers works](https://developers.cloudflare.com/workers/reference/how-workers-works/)
- Vercel multi-tenant (modified 2026-09-08): Hobby 50 custom domains/project; Pro/Enterprise unlimited with soft limits of 100,000 (Pro) and 1,000,000 (Enterprise) domains per project; domain API rate limits per team: add 100/hr, verify 50/hr, remove 100/hr; custom SSL certs and multi-tenant preview URLs Enterprise only; wildcard domains require Vercel nameservers or delegated cert validation; DNS 24-48 h propagation note. — [Vercel multi-tenant limits](https://vercel.com/docs/platforms/multi-tenant-platforms/limits)
- Deno Deploy plans: Free 1M requests/10 apps; Pro $20 50 apps, 5M requests; Builder $200 10,000 apps, 25M requests, 1,000 custom domains. Builds per hour 15/60/250. — [Deno pricing](https://deno.com/deploy/pricing)
- Neon: 100 projects Free/Launch, 1,000 Scale (more on request). Supabase Free: 2 projects. Turso Free: 100 DBs. D1 paid: 1M DBs. — sources above.

### Inferences
- Vercel domain-add limit of 100/hr/team caps bulk onboarding to roughly 2,400 domains/day per team unless raised.

### Gaps
- No independent cold-start benchmark for Workers, Deno or Neon resume; Vercel function limits not fetched; Supabase edge function cold start/limits not fetched.

## Q4. Best pattern for thousands of tiny low-traffic business sites

### Takeaway
Best fit: Cloudflare-style edge model: one WfP dispatch namespace (or a single shared multi-tenant Worker for fixed-functionality sites) with per-tenant D1 (or Turso) database, because idle cost is near zero, provisioning is an API call, and no platform server is on the request path. Shared-DB RLS is the cheapest fallback only if policies are not LLM-generated per site; Supabase/Firebase project-per-site is cost-prohibitive at this scale.

### Cited Findings
- WfP: 1,000 scripts and 20M requests included for $25/month; extra scripts $0.02/month each. — [WfP pricing](https://developers.cloudflare.com/cloudflare-for-platforms/workers-for-platforms/platform/pricing/)
- D1: 100,000 databases included on paid, $0.10 each after, 10 GB each. — [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)
- Vercel itself positions multi-tenant (single deployment) for sites that differ in content/branding and multi-project for custom code. — [Vercel for Platforms](https://vercel.com/docs/platforms)
- Turso: idle databases cost only storage; unlimited databases from $4.99/month. — [Turso pricing](https://turso.tech/pricing)

### Inferences
- Rough math (my arithmetic from the cited prices, not a vendor figure): 3,000 sites on WfP = $25 base + (3,000-1,000) x $0.02 = about $65/month for scripts, plus D1 within included 100,000 databases, plus request/CPU overage; this is orders of magnitude under 3,000 Supabase projects (~$30,000/month at $10 each).
- Custom pages/backend routes per site can be done two ways: (a) one shared Worker reading per-site config plus a per-site DB (cheapest, no per-site code deploy), or (b) per-site user Worker in a dispatch namespace (true custom code, higher blast radius, needs outbound Worker and CPU caps).
- Vercel multi-project at thousands of projects is likely heavier operationally; Vercel multi-tenant (single deployment, tenant routing) fits fixed-feature sites but all tenant logic shares one codebase.
- Per-site Neon is viable if Postgres is required and tenants sit on Free/Launch scale-to-zero, bounded by project caps (100 on Free/Launch, 1,000 on Scale).

### Gaps
- No case study found quantifying a builder platform running thousands of sites on any of these stacks; recommendation rests on published prices and limits.
- Operational burden (migrations across thousands of per-tenant DBs) was not sourced; note as general concern, unverified here.
