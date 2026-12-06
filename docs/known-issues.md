# FORGE known issues

Open bugs (code that does not do what its design says) and scope limits (rules that work but narrow what
FORGE can build). When an item is fixed, set its status to **Fixed** with the commit and decision, and
add a work-log entry. Items are never deleted.

Source of the first list: the audit of 2026-11-08, `D:/FYP/reports/FORGE agent scope review.md`
(evidence, file:line and suggested fix for every item; notes in
`D:/FYP/research_notes/FORGE agent scope review/`). Agent: Clar = Clarification, Plan = Planning,
Retr = Context Retrieval.

## Bugs

| ID | Bug | Agent | Severity | Status |
|---|---|---|---|---|
| KI-01 | The grounding "safety net" matches short brand names as substrings, so "Open job positions" becomes POS/ERP, "Daily soups special" courier, "Striped kurta range" payments (`grounding.py:67-73, 126-127`) | Clar | High | Fixed, see below |
| KI-02 | Unrelated owner lists merge into one form field: testimonials, FAQ, gallery, menu, timeline and order form all become `items`; `categories`, `features` collide; before/after slider images share `photos` (`content_schema.py:38-41, 71-81`) | Plan | High | Fixed, see below |
| KI-03 | A required text the model skips never reaches the rewrite round, so planning fails (`texts.py:56-57`, `planning/nodes.py:232, 262-265`) | Plan | High | Fixed, see below |
| KI-04 | Detailed briefs need more tests than the fixed cap of 15 (one per must feature plus one per form); the run fails or a required test is trimmed (`acceptance.py:29-44`) | Clar | High | Fixed, see below |
| KI-05 | Ticking a page-adding extra (FAQ, legal) at the 10-page cap fails the run after confirmation (`grounding.py:220-240`, `clarification/nodes.py:407-414`) | Clar | High | Fixed, see below |
| KI-06 | Urdu, Arabic or emoji custom features all get the id `custom-item`; the second is dropped, then confirm fails (`brief.py:29-30`) | Clar | High | Fixed, see below |
| KI-07 | Custom parts can never get a data model or API: only catalogue `onSubmit` components count as forms (`assemble.py` `form_sections`) | Plan | High | Fixed, see below |
| KI-08 | Refusal path drops what it promises: `partial` tier never loaded; non-core refusals promise a link button that never enters the brief; a capability beats a valid feature (`catalogue.py`, `slots.py:189-195`, `grounding.py:111-117`) | Clar | Medium | Open |
| KI-09 | `brief.audience` is never filled, yet Planning uses it for copy and the hero relevance rule | Clar→Plan | Medium | Fixed, see below |
| KI-10 | Emails and bare domains in the prompt (`info@x.pk`, "Daraz.pk store") become style references read by Playwright (`reference_style.py:34`) | Clar | Medium | Open |
| KI-11 | Data links are kept only one level deep (booking → class → trainer loses `trainers`), so check 9 fails every round (`assemble.complete_data`) | Plan | Medium | Fixed, see below |
| KI-12 | A user's plan change rewrites all copy without the change text, and a text-stage failure after a change ends the run | Plan | Medium | Fixed, see below |
| KI-13 | Custom features cannot be removed with Edit (`clarification/nodes.py:393-399`, `brief.py:48-52`) | Clar | Medium | Open |
| KI-14 | Code-fixable plan faults waste fix rounds: section/footer/spec page ids not lower-cased; code-added `/blog/[slug]` counts toward the page cap; data prompt never asks for `feature_ids` | Plan | Medium | Fixed, see below |
| KI-15 | Retrieval offers page layouts and site-wide parts as sections ("Live chat" → WhatsApp button); weak plural handling; one generic word is enough to match (`ranker.py:25-32, 46-50`) | Retr | Medium | Open |
| KI-16 | Copy rules misfire on buttons: "Let's talk", cookie "Accept"/"Decline", "Donate", "Enroll" fail the verb check (`texts.py`) | Plan | Medium-Low | Fixed, see below |
| KI-17 | `LocationMap` and `VideoSection` embed any host (no allowlist, no sandbox) | Components | Low-Medium (security) | Fixed, see below |
| KI-18 | Small tidy-ups: `ConfirmationState.decision` lacks `theme_source`; `repairs_used` not reset after edit; unused custom specs count toward the limit; routes keep spaces; `SettingOut.value` only accepts strings; dead `VectorSearcher` | Several | Low | Open |
| KI-19 | The worse-fix guard (D-211) compares only the number of problems, so a fix that swaps one failure for a different one is accepted; it should require strict improvement and no newly failing check | Plan | Medium | Fixed, see below |
| KI-20 | The hero relevance rule fails good headlines: no stemming ("classes" is cut to "clas"), and vague briefs give few business words; all 5 Gemini baseline failures (vague-02 x3, scope-03, personal-03) | Plan | High | Fixed, see below |
| KI-21 | Any text input whose name contains "cta" is treated as a button, so a paragraph such as `cta_body` fails "a button must start with a verb" (`texts.is_button`) | Plan | Medium | Fixed, see below |
| KI-22 | Data links written as `service_id -> services` (MiMo) are not reduced to the entity name, so check 9 fails every fix round; code could normalise them | Plan | Medium | Fixed, see below |
| KI-23 | No limit on output tokens: one OpenRouter reply ran to 131,072 tokens and failed; set a maximum per task in the gateway | Gateway | Medium | Fixed, see below |

| KI-24 | Next.js 16 uses Turbopack by default, which does not run on WebContainers' WebAssembly bindings: the preview must use `next dev --webpack`, and webpack is deprecated in Next.js 16 (D-232). Spike 2026-11-14: `--webpack` works in Chrome | Preview | Medium | Open |
| KI-25 | WebContainers needs a commercial licence for for-profit production use (price on request); free for prototyping and the FYP (D-232) | Preview | Low now, High at launch | Open |

| KI-26 | FORGE's own studio (`frontend/`) runs Next.js 16.4.0, which Next.js reports as having a known security vulnerability (fixed in 16.4.6; the site template already uses 16.4.6) | Studio | High | Fixed, see below |
| KI-27 | Installing packages inside WebContainers never finished in the Claude app's built-in browser (Chrome works): previews must be tested in a normal browser | Preview (dev only) | Low | Open |
| KI-28 | Migration 0008 (`generated_files`) was not applied to the app database; the build step needs it before plan approval works in the studio | Build | High until applied | Fixed (applied 2026-11-14) |

| KI-29 | The model picks nearly the same design direction for every site (Group 2 evaluation, 65 plans: airy 89%, round corners 95%, alternating sections 98%, split hero 82%, columns footer 100%); two different businesses match on 83% of the direction | Plan | High (variety) | Fixed (D-239, run 9, 2026-11-15): code deals a seeded preset direction per business family and the model may change at most 2 choices; sameness fell from ~70% to 44% (near the ~40% random floor). A reference locks its measured choices. Open watch: images still 74% rounded (model edits pull that way) |
| KI-30 | Generated sites store nothing yet: forms show their success message but submissions go nowhere, and live data (time slots, posts, events) is sample data | Site | High (until the backend agent) | Open: backend and database agents (Group 3, items 3.2–3.3) |
| KI-31 | Generated sites use theme-tinted placeholders instead of photos | Site | Medium (demo look) | Open: needs an Unsplash API key from the owner (D-240) |
| KI-32 | The live preview lives in the server's memory; after a restart it is started again from the saved files (`POST .../preview`) | Preview | Medium | Fixed (2026-11-15): reopen checks the right status (`planned`), always asks for a live preview; checked end to end |
| KI-33 | A plan can give the home page only a hero section (seen in the restaurant demo run) | Plan | Medium (quality) | Open |
| KI-34 | The builder evaluation has only 3 custom parts so far, all passing first time: the gate's fix rounds and fallbacks are verified by tests with a fake model, not yet by a live failure | Builder | Medium (evidence) | Open: add harder custom requests to the builder set |
| KI-35 | The Database Agent is tested on local PostgreSQL 18 only. On Supabase, `CREATE EXTENSION btree_gist` and `CREATE ROLE` / `GRANT role TO current_user` are not yet tried (the code falls back to a trigger when the extension is missing) | Database | Medium | Open: one live build with `FORGE_DATABASE=on` |
| KI-36 | Site storage has no migrations: a changed plan recreates the schema (real rows are kept in a renamed copy, not moved) | Database | Low (no published sites yet) | Open: migrations in FYP-2 |
| KI-37 | One time zone (Asia/Karachi) for every site's working hours and notice rules | Database | Low | Open: ask the owner when FORGE serves other countries |
| KI-38 | Library forms send camelCase fields (`fullName`, `serviceId`), and recipe tables use snake_case (`client_name`, `service_id`); nothing maps them yet, so forms still store nothing (KI-30) | Backend | High | Open: the Backend/Integration plan |
| KI-39 | Each answer and each data edit on the plan screen takes about 10 s, although the edit itself is code only: the run is saved to Supabase on every step | Studio | Low | Open: measure where the time goes |
| KI-40 | A preview key lives only in memory: a backend restart (or its automatic reload in development) stops every preview and its key; reopening the project makes a new one | Backend | Low | Open: fine for previews; published sites use their own key (FYP-2) |
| KI-41 | Site keys are cached for 60 s and rate limits are counted in memory, per server process | Backend | Low | Open: move to a shared store if FORGE runs on several servers |
| KI-42 | A new connection to Supabase took about 7 s from this machine (2026-11-24); one round trip ~0.3 s (2026-11-29), so each saved step is slow | Backend | Medium | Mitigated (D-262): an answer 12.5 s → 2.3 s; still open for the build steps |
| KI-43 | Plan check 30 matches a visitor detail by its exact words, so a field with other words ("number of people" against "Guests") does not count; fix rounds did not add a field, and 4 of 12 data evaluation requests stopped there (D2) | Planning | High | Fixed (D-251): code adds the field; D3 12 of 12 planned |
| KI-44 | Model cost was kept only as a total in the run's saved state: Cancel deleted it, a greeting's cost was never kept, the tokens of a failed call were dropped, and no per-call record existed (the LLM_CALL table of D-133 was never built) | Gateway, API | High | Fixed, see below |
| KI-45 | A call that fails with a provider outage (the run pauses, to be continued later) is in `llm_calls`, but not in the run's own total in its saved state, so the $1 cap does not count it | Gateway | Low | Open |
| KI-46 | Sharing through a tunnel (D-274): the address changes each time `scripts/share.py` starts, the PC must stay on and awake, `FRONTEND_URL` must be set to the new address (and the backend restarted) or verification emails open `localhost`; the spend cap counts only calls recorded in `llm_calls` (spending before D-273 is not included, and runs already in progress finish); one shared invite code, not one per person; `.env` has `CORS_ORIGIN` twice (the later `*` wins; harmless while the studio forwards `/api` itself) | Backend | Low | Later (Muhammad, 2026-12-05): build and sign-up limits raised to 1000 and the spend cap switched off so friends can use FORGE freely; only the invite code and OpenRouter's own $5 cap remain. Open: acceptable for a short friends test; the AWS deployment replaces it |

## Scope limits

| ID | Limit | Decided or accidental | Status |
|---|---|---|---|
| SL-01 | Links to outside services (payment link, Calendly, Foodpanda, tickets, Daraz/Shopify, Google review link) are refused as integrations; existing components already accept links | Partly D-136; unlisted-integration rule accidental | Open (needs a D-decision) |
| SL-02 | One failed required text ends planning; all digits banned ("24/7", "3D"); single-word claim lists; relevance rule without stemming | D-205; word lists accidental | Open |
| SL-03 | Pages come from a closed list of 16 kinds (no Admissions, Courses, Careers); custom features have no page and only a short label | Accidental | Open |
| SL-04 | Recoverable situations end as FAILED (ambiguity after 4 questions, ambiguous edits) | Partly D-104 | Fixed, see below |
| SL-05 | Front-end-only features refused: countdown, analytics, several branches, 360 tour, live-stream embed | Accidental | Open (needs a D-decision) |
| SL-06 | Language, content wishes and style notes never reach Planning; no language or RTL field in brief or plan | Accidental | Fixed, see below |
| SL-07 | Build Plan has no SEO head, 404 page, menu labels, missing-photo rule or accessibility requirement | Accidental | Fixed, see below |
| SL-08 | Per-item pages exist only for the blog (no product, portfolio or event detail pages) | Accidental | Open |
| SL-09 | Catalogued features are locked to their own components (cannot go custom) | Plan v2 checks | Open |
| SL-10 | Check 13 forces "should" features with tests into the plan, against the prompt | Accidental | Open |
| SL-11 | Tight limits: 10 API routes, 1 plan change (page limit removed by D-212); prompts over 2,000 characters cut silently | Placeholders (D-135, D-196) | Open |
| SL-12 | The off-topic rule can refuse websites about academic subjects (maths tuition) | Accidental wording | Open |
| SL-13 | Sites look structurally the same: few layout options, Latin-only fonts, no RTL | Partly D-166 | Open |
| SL-14 | Wording and baselines assume a business; refusal reasons contain draft notes ("Confirm …") | Accidental | Open |
| SL-15 | Revisions (D-124) not built; Project Context §2 still says four site types, against D-134 | Known | Open |

## Fixed

| ID | Issue | Fixed by | Status |
|---|---|---|---|
| FX-01 | Planning counted the run's model calls twice (the subgraph returned the whole usage total) | Planning input schema without `usage` (D-206) | Fixed (b04c43b) |
| FX-02 | A 409 after a restart showed an error under a stale confirmation screen | D-207 | Fixed (d782331) |
| FX-03 | Browser-extension attributes on `<body>` raised a hydration error | D-208 | Fixed (d782331) |
| FX-04 | Home planned at `/home` failed planning even after fix rounds | D-210 | Fixed (f06eda9) |
| FX-05 | Incomplete data contracts (empty `used_by`, feature ids, missing form rules) failed good plans; Flash fix rounds made plans worse | D-209, D-211 | Fixed (f06eda9) |
| KI-01 | The grounding "safety net" matches short brand names as substrings, so "Open job positions" becomes POS/ERP, "Daily soups special" courier, "Striped kurta range" payments (`grounding.py:67-73, 126-127`) | Whole-word matching; short all-caps names only in capitals (`grounding._phrase_in`) | Fixed (Phase 0, 2026-11-13) |
| KI-02 | Unrelated owner lists merge into one form field: testimonials, FAQ, gallery, menu, timeline and order form all become `items`; `categories`, `features` collide; before/after slider images share `photos` (`content_schema.py:38-41, 71-81`) | D-213 | Fixed (Phase 0, 2026-11-13) |
| KI-03 | A required text the model skips never reaches the rewrite round, so planning fails (`texts.py:56-57`, `planning/nodes.py:232, 262-265`) | Required texts left empty go to the rewrite round (`texts.text_problems`) | Fixed (Phase 0, 2026-11-13) |
| KI-04 | Detailed briefs need more tests than the fixed cap of 15 (one per must feature plus one per form); the run fails or a required test is trimmed (`acceptance.py:29-44`) | D-212 (no test cap) | Fixed (Phase 0, 2026-11-13) |
| KI-05 | Ticking a page-adding extra (FAQ, legal) at the 10-page cap fails the run after confirmation (`grounding.py:220-240`, `clarification/nodes.py:407-414`) | D-212 (no page limit) | Fixed (Phase 0, 2026-11-13) |
| KI-06 | Urdu, Arabic or emoji custom features all get the id `custom-item`; the second is dropped, then confirm fails (`brief.py:29-30`) | Custom ids fall back to the item id and never repeat (`brief._custom_id`) | Fixed (Phase 0, 2026-11-13) |
| KI-11 | Data links are kept only one level deep (booking → class → trainer loses `trainers`), so check 9 fails every round (`assemble.complete_data`) | `complete_data` follows data links to the end | Fixed (Phase 0, 2026-11-13) |
| KI-14 | Code-fixable plan faults waste fix rounds: section/footer/spec page ids not lower-cased; code-added `/blog/[slug]` counts toward the page cap; data prompt never asks for `feature_ids` | `tidy` lower-cases section, spec and footer page ids; no page cap (D-212); data prompt asks for `feature_ids` | Fixed (Phase 0, 2026-11-13) |
| KI-16 | Copy rules misfire on buttons: "Let's talk", cookie "Accept"/"Decline", "Donate", "Enroll" fail the verb check (`texts.py`) | Text before an apostrophe is the verb ("Let's" -> let); accept, decline, donate, enroll, register and others added | Fixed (Phase 0, 2026-11-13) |
| KI-19 | The worse-fix guard (D-211) compares only the number of problems, so a fix that swaps one failure for a different one is accepted; it should require strict improvement and no newly failing check | D-214 | Fixed (Phase 0, 2026-11-13) |
| KI-09 | `brief.audience` is never filled, yet Planning uses it for copy and the hero relevance rule | D-222 | Fixed (Phase 2, 2026-11-13) |
| KI-12 | A user's plan change rewrites all copy without the change text, and a text-stage failure after a change ends the run | D-220 | Fixed (Phase 2, 2026-11-13) |
| KI-20 | The hero relevance rule fails good headlines: no stemming ("classes" is cut to "clas"), and vague briefs give few business words; all 5 Gemini baseline failures (vague-02 x3, scope-03, personal-03) | D-223 | Fixed (Phase 2, 2026-11-13) |
| KI-21 | Any text input whose name contains "cta" is treated as a button, so a paragraph such as `cta_body` fails "a button must start with a verb" (`texts.is_button`) | D-223 | Fixed (Phase 2, 2026-11-13) |
| KI-22 | Data links written as `service_id -> services` (MiMo) are not reduced to the entity name, so check 9 fails every fix round; code could normalise them | D-223 | Fixed (Phase 2, 2026-11-13) |
| KI-23 | No limit on output tokens: one OpenRouter reply ran to 131,072 tokens and failed; set a maximum per task in the gateway | D-223 | Fixed (Phase 2, 2026-11-13) |
| SL-04 | Recoverable situations end as FAILED (ambiguity after 4 questions, ambiguous edits) | D-219 | Fixed (Phase 2, 2026-11-13) |
| SL-06 | Language, content wishes and style notes never reach Planning; no language or RTL field in brief or plan | D-222 (audience and notes; sites are English only, no language field) | Fixed (Phase 2, 2026-11-13) |
| SL-07 | Build Plan has no SEO head, 404 page, menu labels, missing-photo rule or accessibility requirement | D-221 | Fixed (Phase 2, 2026-11-13) |
| KI-17 | `LocationMap` and `VideoSection` embed any host (no allowlist, no sandbox) | Allow-lists: video embeds only from YouTube and Vimeo players, maps only from Google Maps embeds; anything else shows the empty state | Fixed (Phase 3 Group 1, 2026-11-14) |
| KI-26 | FORGE's own studio (`frontend/`) runs Next.js 16.4.0, which Next.js reports as having a known security vulnerability (fixed in 16.4.6; the site template already uses 16.4.6) | Studio upgraded to Next.js 16.4.6 with eslint-config-next 16.4.6; type check and lint pass, studio checked in the browser | Fixed (2026-11-14) |
| KI-07 | Custom parts can never get a data model or API: only catalogue `onSubmit` components count as forms (`assemble.py` `form_sections`) | A custom spec lists the fields it `sends`; it is then a form like a catalogue one (data call, POST route, form rule) | Fixed (Phase 3 Group 2, 2026-11-14) |
| KI-44 | Model cost lost on Cancel and for failed calls; no per-call record | `llm_calls` (one row per attempt, written as it happens, no cascade delete), cost views, a failed call's spending carried on its error (D-273) | Fixed (2026-12-05, uncommitted) |
| KI-47 | Past 3 live previews the one used longest ago stops; an open studio for it keeps showing a dead address until it is reopened. Each shared preview needs `cloudflared` and takes a few seconds more to start | Studio could ask for its preview again when the frame fails; the cap is `MAX_PREVIEWS` in `agents/preview.py` | Open (D-276) |
| KI-48 | Booking hours (the hours table in Site data) cannot pass midnight: the generated database rule needs a booking to end on the day it starts. Only the opening hours shown on the site (the details form) can | Generate the rule and the free-time list with a next-day end when closing is earlier than opening | Open (D-278) |
| KI-49 | The quick add in the business details form has no photo and shows only the name, price, category, description and required columns; every other column is edited on Site data | Add a photo upload to the card if owners ask | Open (D-279) |
| KI-50 | A website's font that is not in FORGE's fixed list of Google fonts (about 45) is replaced by the nearest of 25 pairs, with a note; the theme card and the colour pick were not checked in a browser | Grow the list; look at the card on the PC | Open (D-281) |
| KI-51 | Sites built before D-282 keep their sample rows, and a menu page shows its sample text while its table is empty (an owner cannot show an empty menu) | Owner's clear-samples button; show the empty menu only when the owner asks | Open (D-282) |
| KI-52 | The cart's Add button exists only on the menu grid component; a price list or product list of another component keeps the plain order form; items with sample ids are matched to the menu by name | Give the other list components the same button | Open (D-283) |
| KI-53 | Customising a component (D-284) is Day 1 only: the code can apply and check a patch, but no planner or model writes one yet, so no site is customised until Day 2. A variant's fix round still asks for whole files until the patch-style fix prompt exists | Plan check 19 and the gate already handle variants; the model step is Day 2 |
| KI-54 | Customising (D-285): real models have now written patches in 3 live trials (menu sizes, sold-out ribbon, sale countdown; $0.0465 in total, each right first time, no fix round, all three built together). Still unproven: a planner-level run (does the planner mark the right section and extra props from a real brief), how the result looks rendered (the countdown on the dark band layout in particular), and the pass rate beyond 3 requests. The writer sometimes tidied unused imports or swapped an icon; the prompt now forbids it. Data-needing requests are only routed by the planner prompt (it must say so in `unsure`), not by a code check; a variant that fails keeps the standard component and the site still builds | A planner-level trial and a look at the rendered result |
| KI-55 | Customising (D-286): 7 of 8 requests right on the first call in the live set; the planner-level run (restaurant brief, sale countdown) also worked: the planner marked the banner (`cta-banner`) with a change sentence and 2 extra props, the writer's first patch was refused as too big (55 lines in a 132-line file) and the second passed, the site built. Seen in a browser: the countdown reads well on the banner's dark band layout (from the earlier recorded patch, not this run's). The owner is now asked for extra-prop values (D-287), but a blank answer falls back to the planner's sample, which can be a date in the past (the countdown then shows nothing). Still open: the planner call cost was not read from the run; the dark-mode switch is added twice (desktop and mobile bar) and only toggles the page's `dark` class; existing raw colours in a library file are replaced by theme colours when it is customised | The split layout screenshot; owner uploads or live data are not covered by customising (a stored value goes through the data design) |
| KI-56 | Business profile (D-289): a stated notice time locks the order notice only when it equals a recipe option (2, 24 or 48 hours); "3 days" is kept as a fact but the planner still chooses. A fact never answers a question the owner has not been shown a recipe for (only switches with a `fact` link are settled). The delivery radius is text only: it is not checked against any address, and branches (Day 3) are recorded but not yet shown | More notice options in the orders recipe, or a number field for notice (Day 3 or later) |
| KI-57 | Day 3 (D-290): visitor reviews come to the owner through the contact form (messages in Site data) and the owner adds chosen ones to the Testimonials list in the business details; the Testimonials section does not yet read approved reviews from a Site data table (needs a reviews recipe whose visible switch starts off, and a second kind of site list next to the one for things for sale). A covered request is only checked to exist in the plan (check 31): the planner may still choose a recipe without the field and then repairs. Suggestions made only from the business type still say "Often useful for a <business>" and do not name the owner's need | The reviews table read is the next step (about one day) |
| KI-58 | Day 5 (D-292): the offline set proves the code on recorded model answers; live (OpenRouter, 2026-12-06): redundant 1, accounted 48/53, 7 of 12 clean; the misses are the model reading a request differently (an item question in R11, no Instagram suggestion in R3 and R10, "Your choice" where the recorded reading said "Included"). Cost per request is not recorded. The review question always says "reviews" even when the owner asked for a forum or comments; suggestions made only from the business type give generic reasons. |
