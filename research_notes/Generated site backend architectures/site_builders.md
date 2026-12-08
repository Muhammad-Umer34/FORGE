# Hosted site builders: backend logic, data and custom pages (as of Dec 2026)

Research depth: ~14 tool calls. Official docs where fetched; search-summary-only claims are marked. Several areas are thin (see Gaps).

## Do published sites call the platform's central backend at runtime, and through what interface?

### Takeaway
Wix and Webflow follow the "shared multi-tenant platform backend" model: published pages read and write platform-hosted data (Wix Data collections, Webflow CMS) through platform SDKs or APIs. Shopify's Storefront API is the same shared-backend pattern, exposed as GraphQL to headless frontends. Per-site code exists as a bounded add-on: Velo backend files, Webflow Cloud (Cloudflare Workers), Hydrogen/Oxygen. Framer's documented developer surface is mostly editor-side (plugins) and a server API that edits the project, not a runtime backend.

### Cited Findings
- Wix Data API can be used in a site's frontend or backend code; collections are hosted by Wix; item size max 500 KB; eventual consistency with a primary DB plus geographically dispersed mirrors (reads hit nearest mirror; `consistentRead: true` forces primary); `SuppressAuth` option overrides permission checks in backend code. — [Wix Data intro](https://dev.wix.com/docs/velo/apis/wix-data/introduction)
- Wix Data stores in a "schemaless database behind the scenes" with a non-enforced schema per collection that drives CMS UI and element binding. — [Wix Data intro](https://dev.wix.com/docs/velo/apis/wix-data/introduction)
- Wix can connect external database collections and use the same Wix Data APIs against them (15 s timeout). — [Wix data features](https://dev.wix.com/docs/develop-websites/articles/coding-with-velo/premium-plans/data-platform-features.md)
- Wix's docs banner (2026) describes a "headless" mode: pages are code in any web technology, "Wix runs the backend", via Wix MCP/skills/CLI, hosted on Wix or another host; business features listed include store, bookings, events, forms, members, blog, restaurant. — [Wix docs page header](https://dev.wix.com/docs/velo/apis/wix-data/introduction)
- Wix Router docs show SDK use (`@wix/data` `items.query`) inside Velo router handlers, i.e. hybrid Velo + JS SDK. — [About routers](https://dev.wix.com/docs/develop-websites-sdk/code-your-site/build-a-custom-backend/routers/about-routers.md)
- Wix search summary: Velo exposes backend functions to the client via web modules (ES modules) and exposes HTTP functions for the site as an API; routers are for browser navigation, API traffic belongs in HTTP functions. (search-result summary only, not fetched from the reference pages) — [Wix router search results](https://dev.wix.com/docs/velo/api-reference/wix-router/coding-with-the-router-api)
- Webflow Data API (REST, Bearer token in `authorization` header) is rate limited per API key; Content Delivery API requests served from CDN cache are effectively unlimited, uncached ones count. — [Webflow rate limits](https://developers.webflow.com/data/reference/rate-limits.md)
- Webflow Cloud: hosting environment for framework apps (Next.js, Astro, Vite/React/Vue/Svelte) and static apps, deployed from a GitHub repo, served either at a path of the site (e.g. `my-site.webflow.io/my-app`) or on its own root; storage options SQLite, Key Value Store, Object Storage. — [Webflow Cloud intro](https://developers.webflow.com/webflow-cloud/intro.md)
- Webflow Cloud runtime is Cloudflare Workers (the limits page points to Cloudflare Workers docs). — [Webflow Cloud limits](https://developers.webflow.com/webflow-cloud/limits.md)
- Shopify Storefront API: legitimate buyer traffic is not rate limited (2023 changelog); Hydrogen ships a typed `gql()` Storefront client, a Storefront API proxy request handler, and a Customer Account API client where the developer builds account pages and stores tokens (e.g. HttpOnly cookie). — [Shopify changelog](https://shopify.dev/changelog/remove-rate-limits-on-the-storefront-api), [Hydrogen docs](https://shopify.dev/docs/storefronts/headless/hydrogen)
- Framer Server API lets a server script update and publish a Framer project without the editor open (examples: sync Notion DB to CMS and publish, REST tool connections, Slack-driven MCP server); Framer plugins only run while Framer is open in a client. — [Framer Server API intro](https://www.framer.com/developers/server-api-introduction)
- Framer docs navigation lists Fetch ("API endpoints designers can use without code"), plugins, code components (React with visual controls) and code overrides (HOCs). (search snippets) — [Framer developers](https://framer.com/developers/)
- Squarespace exposes Commerce APIs (REST, with webhooks) for external apps, and custom code via code blocks and code injection on 7.1. (search summary) — [Squarespace developers](https://developers.squarespace.com/)
- WordPress.com is a hosted WordPress where per-site PHP plugin code runs (see custom-code section); this is per-site code rather than a shared SDK backend. — [WordPress.com plan summaries](https://eseospace.com/blog/wordpress-com-plans/)

### Inferences
- Pattern split: (a) closed shared backend + SDK (Wix, Squarespace, Webflow CMS), (b) shared commerce backend + open frontend you host (Shopify Hydrogen/Oxygen or Next.js on Vercel), (c) per-site compute added as a separate runtime (Webflow Cloud on Workers), (d) per-site full stack (WordPress.com).
- Wix is the closest analog to "generated site calls one central multi-tenant backend" because even external/headless frontends call Wix-run business APIs.

### Gaps
- Did not retrieve Wix HTTP functions / web module reference pages, nor the Wix JS SDK (`@wix/sdk`) auth model for headless sites.
- Framer: no official doc retrieved on runtime CMS delivery, form backend or Fetch limits.
- Squarespace Forms/Scheduling API details unverified (third-party only).

## How are custom pages and routes added?

### Takeaway
All platforms support "dynamic pages from a collection" as the first-party, no-code route mechanism; code-defined routing is gated by plan and framework (Wix `routers.js`, Hydrogen/React Router routes, Webflow Cloud apps mounted under a path).

### Cited Findings
- Wix: dynamic pages automatically create a router behind the scenes and handle SEO; custom routers are defined in one backend file `routers.js` with `<prefix>_Router(request)` and `<prefix>_Sitemap(sitemapRequest)`; responses via `ok()`, `notFound()`, `redirect()`, `forbidden()`, `sendStatus()`; page gets data through `getRouterData()`; routers can authenticate visitors and return custom HTTP codes; router handlers must use Velo syntax; supported in Wix Studio and Wix Editor, editor/Wix IDE/local IDE. — [About routers](https://dev.wix.com/docs/develop-websites-sdk/code-your-site/build-a-custom-backend/routers/about-routers.md)
- Wix router caching and four hooks exist (beforeRouter, customizeQuery, afterRouter...). (search summary) — [Wix router search results](https://dev.wix.com/docs/velo/api-reference/wix-router/coding-with-the-router-api)
- Shopify Hydrogen: starter uses React Router 7 framework mode deployed to Oxygen (Next.js template deploys to Vercel); Hydrogen claims only a few routes like `/api/cart` and `/checkout`; the framework router handles the rest; unmatched paths check the store's URL redirects before 404. — [Hydrogen docs](https://shopify.dev/docs/storefronts/headless/hydrogen)
- Webflow: custom full-stack apps attach as Webflow Cloud apps mounted at a path of the site; 5 apps per site on Starter/Basic, 15 on CMS/Business/Ecommerce, 50 on Team/Enterprise. — [Webflow Cloud limits](https://developers.webflow.com/webflow-cloud/limits.md)
- Framer: code components and overrides add behavior in pages; CMS drives collection pages. (search snippets only) — [Framer docs](https://framer.com/docs/)

### Inferences
- A generator emitting "collection + dynamic page template" maps directly onto Wix dynamic pages and Webflow collection pages; custom routing is the escape hatch.

### Gaps
- Webflow collection-page mechanics and CMS item limits, Framer CMS limits and Squarespace custom routing were not retrieved.

## Tenant isolation, rate limiting and authentication for the shared backend

### Takeaway
Isolation is logical (multi-tenant DBs) on most plans, with dedicated DBs at the top tier (Wix Business Elite). Rate limits are per site/plan (Wix per-minute read/write quotas) or per API key (Webflow, Squarespace). Shopify uses a leaky-bucket cost model for admin APIs and none for legitimate storefront buyers.

### Cited Findings
- Wix: free and most premium sites are in large multi-tenant databases ("doesn't mean a site's data is exposed"); Business Elite gets dedicated databases; other plans get 3 regular + 1 unique index. — [Wix data features](https://dev.wix.com/docs/develop-websites/articles/coding-with-velo/premium-plans/data-platform-features.md)
- Wix: separate read and write requests-per-minute quotas per site; exceeding returns `WDE0014`; each `include()` counts as a read; payload 512 KB per single-item request (`WDE0009`), 4 MB bulk (`WDE0109`); timeouts 5 s CMS (10 s Business Elite/Elite), 15 s external DB (`WDE0028`); Blocks apps' data requests count against the installing site's quota. Numeric per-plan RPM values were not in the fetched page. — [Wix data features](https://dev.wix.com/docs/develop-websites/articles/coding-with-velo/premium-plans/data-platform-features.md)
- Wix collection permissions determine which visitors can run functions; backend can override with `SuppressAuth`. — [Wix Data intro](https://dev.wix.com/docs/velo/apis/wix-data/introduction)
- Webflow Data API: 60 req/min (Starter, Basic), 120 (CMS, Ecommerce, Business), custom for Enterprise; per API key; 429 with `Retry-After`; site publish 1 per minute. — [Webflow rate limits](https://developers.webflow.com/data/reference/rate-limits.md)
- Squarespace Commerce API: 300 req/min, 429 with one-minute cool-down. (search summary) — [Squarespace rate limits](https://developers.squarespace.com/commerce-apis/rate-limits)
- Shopify: Admin GraphQL limits are query-cost based, REST is request bucket; most limits are leaky bucket; Storefront API still throttles bots/crawlers and has a checkout-creation throttle returning a "200 Throttled" response. — [Shopify API limits](https://shopify.dev/docs/api/usage/limits.md), [Storefront checkout throttle](https://shopify.dev/changelog/storefront-api-checkout-throttle)
- Webflow Cloud isolation is per-app/environment (10 environments per app, env vars per environment, bindings to per-site SQLite/KV/object storage). — [Webflow Cloud limits](https://developers.webflow.com/webflow-cloud/limits.md)

### Inferences
- Because Wix applies RPM per site, noisy-neighbor protection is built into the quota rather than separate infra, except at the Elite tier.

### Gaps
- Numeric Wix RPM per plan (separate article), Shopify Storefront token model (public vs private tokens) and Squarespace auth details not retrieved. Framer limits unverified.

## First-party versus third-party features (forms, bookings, payments)

### Takeaway
Wix is the most first-party-heavy (store, bookings, events, forms, members, blog, restaurant all as platform "Business Solutions" with APIs); Shopify commerce is first-party and extended through apps and Functions; Webflow and Framer lean on integrations plus CMS.

### Cited Findings
- Wix lists business features as built in: store, bookings, events and tickets, restaurant, blog, forms, members. — [Wix docs header](https://dev.wix.com/docs/velo/apis/wix-data/introduction)
- Wix app collections (from Wix apps) are separate from user collections; aggregations cannot be used on them; items there do not count toward the site's collection item limit. — [Wix Data intro](https://dev.wix.com/docs/velo/apis/wix-data/introduction), [Wix data features](https://dev.wix.com/docs/develop-websites/articles/coding-with-velo/premium-plans/data-platform-features.md)
- Webflow Logic and User Accounts: Webflow's 2024 plan update said customers could keep activating them through Jan 31, 2025, suggesting phase-out; I could not confirm current status. (inference from search summary) — [Webflow 2024 pricing update](https://webflow.com/blog/pricing-and-product-updates-wxp-2024)
- Shopify Functions run up to ~11 million Wasm instructions for carts up to 200 lines (scales for larger carts); JS functions cost more instructions than Rust; a community post cites a 256 KB Wasm size limit and no network calls (unconfirmed on official pages). — [Optimize instruction counts](https://shopify.dev/docs/apps/build/functions/optimize-instruction-counts), [community post](https://community.shopify.dev/t/javascript-function-wasm-size-doubles-on-shopify-cli-4-4-0-exceeds-256kb-deploy-fails-with-version-couldnt-be-created/36487)
- Squarespace Forms API reportedly Business-plan-and-up (third-party, unverified). — [Squarespace search results](https://developers.squarespace.com/)

### Inferences
- Hydrogen storefronts still use Shopify checkout (`/checkout` route is Shopify-claimed), keeping payments first-party.

### Gaps
- Framer form handling, Webflow native forms/bookings, Wix Bookings API specifics, Shopify app proxy/extension model: not retrieved.

## Platform limits and costs of custom code

### Takeaway
Custom code ranges from free-within-plan (Velo, quotas bound by plan) to metered usage billing (Webflow Cloud, May 2026 pricing change) to separate hosting (Hydrogen on Oxygen, WordPress.com plans with developer tools).

### Cited Findings
- Webflow Cloud limits (Cloudflare Workers): 64 MB worker bundle, 30 s CPU per request, 128 MB memory, 20 s request timeout, 6 simultaneous outgoing requests, 1,000 subrequests, 100 MB request body, 10 environments per app, log retention 1 h (Starter/Basic) to 3 days (Team/Enterprise). — [Webflow Cloud limits](https://developers.webflow.com/webflow-cloud/limits.md)
- Webflow Cloud storage by plan: Free/Starter/Basic 100 MB SQLite, 100 MB KV, 1 GB object storage; Premium 200 MB/200 MB/2 GB; Business 1 GB/500 MB/5 GB; KV reads 100K to 500K/day. — [Webflow Cloud limits](https://developers.webflow.com/webflow-cloud/limits.md)
- Webflow Cloud usage is metered on site plans (monthly request and CPU limits, grace period before overage); May 2026 pricing change reportedly altered numbers (one snippet cites web app requests 10M to 2M and CPU 120 to 30 but could not be confirmed per plan). — [Webflow Cloud pricing blog](https://webflow.com/blog/webflow-cloud-pricing), [May 2026 pricing help article](https://help.webflow.com/hc/en-us/articles/51059955082387)
- Wix: data quotas and timeouts depend on premium plan; downgrade keeps data but blocks writes above quota; deleting data to get under quota can take up to 1 hour to re-enable writes. — [Wix data features](https://dev.wix.com/docs/develop-websites/articles/coding-with-velo/premium-plans/data-platform-features.md)
- WordPress.com: reportedly since April 2, 2026, plugin install is available on all paid plans; Business/Commerce retain SFTP/SSH, WP-CLI, GitHub deployments, staging; caching/security/backup/database plugins blocked. Sources are SEO blogs and prices conflict. — [eseospace](https://eseospace.com/blog/wordpress-com-plans/), [blogrecode](https://blogrecode.com/wordpress-com-plugins-on-all-plans-what-changed/)
- Shopify Hydrogen docs page did not state Oxygen limits or cost. — [Hydrogen docs](https://shopify.dev/docs/storefronts/headless/hydrogen)
- Squarespace code injection limit is a fixed size same for all plans; no official number found. — [SquareKicker](https://squarekicker.zendesk.com/hc/en-us/articles/41061520017945-Squarespace-Storage-Code-Injection-Area-Limits)

### Inferences
- Webflow Cloud's Cloudflare Workers backing means a bounded per-request compute model comparable to what a generated-site backend would face on edge runtimes.

### Gaps
- Oxygen limits/pricing, Velo backend execution time limits (the quotas page returned 404), Wix plan prices, Framer plan limits, Squarespace plan gating of developer features, exact Webflow Cloud overage prices.
