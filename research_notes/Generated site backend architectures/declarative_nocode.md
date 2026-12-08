# Declarative / no-code backend approaches for generated sites (state as of Dec 2026)

Method note: sources are official docs fetched Dec 2026 (page dates mostly not shown; "stable"/current docs). Several fetches returned only partial page content; claims not in a fetched source are in Gaps or Inferences. Web-search snippets (secondary) are flagged.

## 1. How Bubble and Retool let users add backend behaviour without code; where it executes; limits and lock-in

### Takeaway
Both add backend behaviour as configuration (workflows/queries) executed inside the vendor's own runtime. Bubble's runtime is a vendor-run multi-tenant cloud, metered by "workload units"; Retool Workflows run on Retool Cloud or a self-hosted container with explicit per-run limits. The exposed surface is declarative but the guard rails (privacy rules, auth mode flags) are easy to misconfigure, and the logic is not portable.

### Cited Findings
- Bubble Data API is off by default; enabled in Settings > API per data type. Access is governed by each data type's privacy rules, with separate Create/Modify/Delete-via-API options, all disabled by default on existing rules. Auth modes: none, as a User, as admin; bearer tokens. — [Bubble manual: Data API](https://manual.bubble.io/core-resources/api/the-bubble-api/the-data-api)
- Bubble backend (API) workflows are exposed at `https://appname.bubbleapps.io/api/1.1/wf/workflow_name` once "Enable Workflow API and backend workflows" is on; they run server-side (no page elements). A per-workflow "Expose as a public API workflow" checkbox controls external calls. Auth options: none required, user and admin, admin only. — [Bubble manual: Workflow API](https://manual.bubble.io/core-resources/api/the-bubble-api/the-workflow-api)
- Bubble "Ignore privacy rules" option makes a workflow run with admin-level data access; combined with "None required" auth it exposes data to any caller. Bubble itself warns of this. Returned lists are capped at 50 entries (use Data API pagination for more). — [Bubble manual: Workflow API](https://manual.bubble.io/core-resources/api/the-bubble-api/the-workflow-api)
- Bubble metering: legacy "capacity" (throttling) was replaced in April 2023 by monthly workload units (WU) covering database operations, workflows and web interactions; overages/add-ons only on Starter/Growth/Team (not Free/Agency); very high tiers go to custom quote. Plan allowance figures conflicted across third-party sources and are unverified. — [Bubble manual: workload](https://manual.bubble.io/help-guides/workload), [pricing FAQ](https://manual.bubble.io/account-and-marketplace/account-and-billing/pricing-plans/pricing-faq) (search-snippet derived; secondary figures in Capterra/blogs conflict)
- Retool Workflows: blocks (resource queries, code, loops) chained and started by schedule, webhook, or query triggers. — [Retool Workflows docs](https://docs.retool.com/workflows/), [triggers](https://docs.retool.com/workflows/concepts/triggers)
- Retool Workflow limits: async run timeout 30h; synchronous 15 min until first webhook Response block; Cloud run memory 2.5GB; Cloud rate limits 100 concurrent runs per 15 min and burst 200 triggers per 10 s; 50 in-flight outbound requests per workflow; code block default 10 s (up to 10 min on Cloud, 24 days self-hosted); schedule minimum 1 minute with jitter. Self-hosted limits are unlimited/off by default and set via env vars (e.g. `WORKFLOW_REQUEST_CONCURRENCY_LIMIT`, `WORKFLOW_MEMORY_LIMIT_MBS`) on the `code-executor` container. — [Retool: workflow limits](https://docs.retool.com/workflows/concepts/limits)

### Inferences
- Where it executes: Bubble = vendor's central multi-tenant runtime only (no self-host option found); Retool = vendor cloud or customer-hosted. Both mean the generated site's behaviour lives in a runtime the site author does not control.
- Lock-in: workflow definitions are in proprietary formats; I found no documented export to portable code. The Bubble privacy-rule + API-flag model shows the typical failure: security is a per-endpoint toggle, not enforced by construction.
- Per-tenant metering (WU, concurrency caps) is the mechanism these platforms use to contain noisy neighbours, and it is a model a platform gateway would need to replicate.

### Gaps
- No verified current (2026) Bubble WU allowance per plan; sources conflict. No verified statement on export portability for Bubble or Retool logic. Retool pricing unit not retrieved. Bubble's execution infrastructure details not found.

## 2. How PostgREST, Hasura and similar generate routes from a schema; auth/RLS; pitfalls

### Takeaway
Schema-to-API tools (PostgREST, Supabase REST, Hasura) derive endpoints from DB structure and push authorization into the database (roles + RLS) or a permission metadata layer. It removes hand-written CRUD cleanly, but security is only as good as the policies, and anything beyond CRUD needs DB functions or an escape hatch.

### Cited Findings
- PostgREST uses an "authenticator" login role that does `SET LOCAL ROLE` per request to the role named in the JWT `role` claim (configurable via `jwt-role-claim-key`), else an anonymous role; authorization lives in the database; `alg=none` rejected; JWKS and asymmetric keys supported; `db-pre-request` function can block requests after role switch. — [PostgREST auth docs](https://docs.postgrest.org/en/stable/references/auth.html)
- PostgREST detail pitfall: signature-valid JWTs are cached even if claims fail; the cache resets only when `jwt-secret` changes and config reloads. — [PostgREST auth docs](https://docs.postgrest.org/en/stable/references/auth.html)
- PostgREST ships as a static binary/Docker image and supports PostgreSQL 14+. — [PostgREST install](https://docs.postgrest.org/en/stable/explanations/install.html)
- Hasura v2: permissions per table, role and operation (select/insert/update/delete) with row and column rules, presets, backend-only mutations, aggregation permissions and row fetch limits; role from `X-Hasura-Role` session variable; a GraphQL request is compiled to a single SQL query with permission constraints. Default-deny was not confirmed from the fetched page. — [Hasura v2 permissions](https://hasura.io/docs/2.0/auth/authorization/permissions/)
- Hasura DDN (v3) is a metadata-driven layer over the OpenDD and NDC specs, auto-generating metadata from connected sources; no in-place upgrade from v2; DDN did not support database migrations or API limits per its feature-availability docs. — [Hasura DDN docs](https://hasura.io/docs/3.0/upgrade/overview/), [feature availability](https://hasura.io/docs/3.0/upgrade/feature-availability/), [launch post](https://hasura.io/blog/launching-hasura-ddn)
- Supabase RLS: enable RLS on every table in an exposed schema; without it any role with a grant can read/write; grants and policies are separate checks; policies without `to` apply to `anon` too; views bypass RLS unless `security_invoker=true` (PG15+); `user_metadata` is user-editable so unsafe for authorization; JWT claims can be stale; mutually-referencing policies cause recursion; secret/service key bypasses RLS and must stay server-side. — [Supabase RLS docs](https://supabase.com/docs/guides/database/postgres/row-level-security)
- Real-world failure: CVE-2025-48757 (Lovable, disclosed May 2025): generated apps with missing/insufficient RLS let unauthenticated callers read/write DB data; reported 170 of 1,645 analysed projects (10.3%) exposed. Severity scores and wider scan counts differ across secondary sources (CVSS 9.3 vs 9.8). Vendors argue config responsibility lies with customers. — [Feedly CVE entry](https://feedly.com/cve/CVE-2025-48757), [Superblocks write-up](https://www.superblocks.com/blog/lovable-rls-breach), [UpGuard](https://www.upguard.com/blog/everything-everywhere-systemic-data-exposure-in-supabase-apps) (search-snippet based)
- Config-driven CMS variant: Strapi generates routes per content type but customisation (controllers, services, middlewares, lifecycle hooks) is code; Payload access control is JavaScript functions, and its Local API skips access control unless `overrideAccess: false`. — [Strapi backend customization](https://docs.strapi.io/cms/backend-customization), [Payload access control](https://payloadcms.com/docs/access-control/overview)

### Inferences
- A schema/route manifest is naturally "CRUD + policy". Business logic (payments, email, multi-step flows) falls to DB functions, webhooks or code hooks, which reintroduces code.
- For AI-generated sites, the main risk is the generator forgetting or weakening policies; a platform doing this should deny-by-default and lint manifests (fail the build if a table has no policy), rather than relying on author discipline.
- Per-tenant isolation in one shared DB would depend on tenant-scoped roles/claims; a separate schema or DB per site reduces blast radius but costs more.

### Gaps
- Directus docs fetch 404'd; Directus behaviour (data-model-driven API, Flows) not verified here. Sanity not covered (no source fetched). OpenAPI-driven route registries and JSON-schema-driven CRUD generators (e.g. express-openapi style) were not researched with sources. PostgREST performance and schema-cache pitfalls not retrieved. Hasura default-deny unconfirmed.

## 3. When to embed third-party SaaS (forms, bookings, payments) rather than own the backend

### Takeaway
For well-bounded, compliance-heavy or abuse-prone functions (payments, spam-filtered forms, scheduling), embeds/hosted links remove the need for a backend and shift liability, at the cost of limited customisation, per-plan quotas, and a dependency on the vendor.

### Cited Findings
- Stripe Payment Links: no-code, Stripe-hosted page, "limited" customisation (20 preset fonts, 3 border-radius options, logo/background/button colours), 40+ payment methods, automatic receipts, embeddable buy button, API to create/manage links, PCI handled; compared with Invoicing and Checkout, links lack partial payments/quotes. — [Stripe Payment Links docs](https://docs.stripe.com/payment-links)
- Formspree plans (verified from plans page): Free 50 submissions/month, Personal 200, Professional 2,000, Business 20,000; webhooks and Zapier only from Professional; ML spam filter on all plans; API access from Professional; archive 30 days on Free. — [Formspree plans](https://formspree.io/plans)
- Airtable as backend: API limited to 5 req/s per base, 50 req/s per user token, 429 then 30 s penalty; Airtable recommends a caching proxy for high read volume. — [Airtable rate limits](https://airtable.com/developers/web/api/rate-limits)
- Notion as backend: 600 req/min per connection (Business/Enterprise) or 180 otherwise; ~3 req/s on data source queries; shared per-workspace limit; 429/529 handling; request size caps (e.g. 500KB payload, 2000-char rich text). — [Notion request limits](https://developers.notion.com/reference/request-limits)

### Inferences
- Airtable/Notion limits (single-digit req/s per base, shared per workspace) make them fine for low-traffic form storage but poor as a primary read path for public sites unless cached.
- Embed vs own: embed where the vendor carries PCI/spam/availability obligations (payments, forms, scheduling); own the backend where data model, auth or per-user logic is the product. A declarative manifest can reference embeds as a first-class "capability" (e.g. `form: formspree:<id>`, `checkout: stripe-link`), giving new behaviour without server code.
- Webhooks from these vendors (Stripe payment events, Formspree webhooks) still require some receiving endpoint if the site must react; that is the point where a minimal central endpoint or serverless function is needed.

### Gaps
- Cal.com (docs fetch 403/ENOTFOUND) and Calendly embed details, Basin pricing, Cal.com licence/self-host terms not verified. Stripe Checkout Sessions (server-created) limits not retrieved beyond comparison with Payment Links.

## 4. Plugin/extension models (Shopify, WordPress, Wix) and safe third-party backend code

### Takeaway
Marketplaces get safe third-party backend behaviour in two ways: the app author hosts the backend (Shopify apps, extension-only apps hosted by Shopify) or code runs in a vendor sandbox with quotas (Shopify Functions, Wix Velo). In-process plugin models (WordPress) show the cost of trusting third-party code in the host.

### Cited Findings
- Shopify extensions: extension-only apps need no developer-hosted backend since Shopify hosts them (custom distribution only); UI extensions have a 64 KB compressed size limit (128 KB for full-page customer account extensions); app config and extensions are versioned together and can be reverted; some extension types need review. — [Shopify app extensions](https://shopify.dev/docs/apps/build/app-extensions)
- Shopify Functions: logic compiled to WebAssembly (Rust/JS), invoked by Shopify during the customer journey, input is JSON from a GraphQL input query, output is JSON of operations; cannot be called by URL; public apps with functions work on any plan, custom apps need Plus. Specific execution/memory limits not found on fetched page. — [Shopify Functions](https://shopify.dev/docs/apps/build/functions)
- Wix: Velo backend (web modules, HTTP functions) is quota-limited per site; Blocks apps can be published to the App Market after review, but a 2025-07-02 feature-request page states code-only apps cannot currently be published to the market, and Blocks apps are not supported in the Harmony editor. — [Wix Velo backend quotas](https://support.wix.com/en/article/velo-about-backend-quotas), [Wix Blocks code-only apps](https://support.wix.com/en/article/wix-blocks-request-publishing-code-only-apps-in-the-app-market), [Blocks move from Velo packages](https://support.wix.com/en/article/wix-blocks-move-from-velo-packages-to-apps)
- WordPress (in-process plugins): Patchstack reports 11,334 new WordPress ecosystem vulnerabilities in 2025 (+42% vs 7,966 in 2024), ~91% in plugins, ~46% unpatched at disclosure, weighted median ~5 hours from disclosure to mass exploitation, Broken Access Control most exploited. Figures come from secondary coverage; I could not open the full report, and counts for core differ between sources. — [Patchstack 2026 report page](https://patchstack.com/whitepaper/state-of-wordpress-security-in-2026/), [Dev.to summary](https://dev.to/cifi/43-wordpress-security-data-points-that-should-change-how-you-build-sites-in-2026-fjl) (secondary)

### Inferences
- Safe-extension patterns observed: (a) out-of-process, vendor-authenticated apps; (b) deterministic Wasm functions with defined JSON I/O and no direct URL exposure; (c) review gating plus versioned deploy/revert; (d) quotas. WordPress's in-process model shows the risk of (none of these).
- For a platform, an "extension" could be a manifest-declared capability handled by a sandboxed function (Wasm/isolates) with explicit inputs and quotas, instead of editing central backend code.

### Gaps
- Shopify Functions numeric limits and WordPress/Wix review-process specifics not retrieved. Wix Velo sandbox details thin. Not verified whether Wix limit of 14 s calls is current (forum-sourced).

## 5. Failure modes of centralised gateways: bottleneck, blast radius, extension difficulty

### Takeaway
Direct sources on gateway failure modes were limited; the available evidence is vendor limits that show how centralised multi-tenant runtimes protect themselves, plus the misconfiguration blast radius seen in schema-driven stacks.

### Cited Findings
- Retool Cloud caps concurrency (100 concurrent runs per 15 min, burst 200 per 10 s) and per-workflow outbound requests (50 in flight) while self-hosted is unlimited by default: shows noisy-neighbour control is a platform duty in a shared runtime. — [Retool workflow limits](https://docs.retool.com/workflows/concepts/limits)
- Bubble moved from throttling (capacity) to metered workload so heavy apps are billed rather than throttled; overages unavailable on Free and Agency plans. — [Bubble pricing FAQ](https://manual.bubble.io/account-and-marketplace/account-and-billing/pricing-plans/pricing-faq) (search-snippet derived)
- Airtable and Notion shared-limit models (per-base 5 rps; per-workspace shared Notion limit with Retry-After possibly over 60 s) show how a single upstream limit becomes a shared bottleneck across all consumers. — [Airtable](https://airtable.com/developers/web/api/rate-limits), [Notion](https://developers.notion.com/reference/request-limits)
- Hasura DDN lacked API limits and migrations at the time of docs. — [Hasura DDN feature availability](https://hasura.io/docs/3.0/upgrade/feature-availability/)
- CVE-2025-48757 shows blast radius when generated per-app config (RLS) is wrong across many apps from one generator. — [Feedly](https://feedly.com/cve/CVE-2025-48757)

### Inferences
- Central gateway risks (reasoned, not sourced): single point of failure and shared rate-limit pool; a bad manifest or a bug in the generic route engine affects all tenants; every new behaviour type requires a platform release unless the manifest language is extensible, which tends to drift toward a Turing-complete DSL or an escape hatch (hooks/functions), as seen in Strapi/Payload and Retool code blocks.
- Mitigations suggested by the evidence: per-tenant quotas, versioned manifests with revert (Shopify), deny-by-default policy linting, sandboxed function extension points, and optionally self-hosted/isolated runtimes for heavy tenants (Retool self-hosted model).

### Gaps
- No primary 2025-2026 architecture write-up on API-gateway bottlenecks for multi-tenant site generators found; this section is mostly inference. Kong/Envoy/OpenAPI-registry specifics not researched.
