# FORGE progress

How FORGE is getting better, measured: every evaluation run with its numbers and what caused the change, and every
issue met on the way with how it was found and fixed. Updated with every evaluation run and every issue found
(rules in `README.md`). Details: decisions in `decision-log.md`, work in `worklog.md`, open items in `known-issues.md`.

## 1. Scoreboard

The fixed evaluation set (D-217): 27 briefs in 9 groups (simple info site, forms, booking, blog or events, vague,
Roman Urdu, out of scope, personal or non-business, style reference), answered by a strict simulated owner. Early
runs used 24 briefs in 8 groups; the style-reference group was added for D-237/D-239 (2026-11-15). Run count varies
(2 or 3 runs per brief, or a subset). Run with `scripts/run_eval.py`; full per-run results go to `scripts/runs/`
(gitignored, so the numbers are copied into the scoreboard below). The milestone runs behind the before/after story
are kept as files in `docs/eval-runs/`.

- **Correct outcome**: the run ended as the brief expects (a plan, or a polite refusal for out-of-scope requests).
- **Valid plans**: share of the briefs that should be planned that ended with an approved-ready plan.
- **Coverage**: share of the brief's must-have features found in the plan (a failed run counts all as missing).

| # | Date | Code | Models (clarification / planning) | Runs | Correct | Valid plans | Coverage | Fix rounds | Cost per run | Time per run | What changed the numbers |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-11-13 | a6b8e06 (Phase 1) | Gemini 3.8 Flash / 2.5 Pro | 1 | 1/1 | 1/1 | 100% | 0 | $0.030 | 42 s | First live run of the runner (booking-01 only), to measure cost |
| 2 | 2026-11-13 | a6b8e06 | Gemini 3.8 Flash / 2.5 Pro | 73 | 2026-12-06 | The summary hid what became of the owner's requests; two near-identical choices were asked; "We added WhatsApp chat" after the owner asked for it | Restaurant request complaint (H10, H12) | The summary listed features, not requests | "What we heard from you", same-kind choices skipped, evidence-based review (Day 4) | D-291 |
| 72 | 1.4% | – | – | – | – | – | **Not valid**: 71 runs stopped at the first call by a gateway bug (parallel Vertex clients, issue 9 below) |
| 3 | 2026-11-13 | 6e82e0a (baseline) | Gemini 3.8 Flash / 2.5 Pro | 72 | **93.1%** | 92.4% | 92.0% | 0 | $0.027 | 47 s | **Baseline.** All 5 failures: the hero relevance rule (vague-02 ×3, scope-03, personal-03) |
| 4 | 2026-11-13 | 6e82e0a | OpenRouter: GPT-6 Luna / MiMo v2.6 Pro | 72 | 93.1% | 92.4% | 89.9% | 0.28 | $0.009 | 134 s | Provider comparison (D-218). Same correct rate, weaker plans (dropped sections, bad data links), 2.8× slower, 3× cheaper. Gemini kept |
| 5 | 2026-11-13 | 0e8a97f (Phase 2) | Gemini 3.8 Flash / 2.5 Pro | 72 | **100%** | **100%** | **97.8%** | 0 | $0.030 | 51 s | The hero relevance fix (D-223) turned the 5 failed runs into plans; coverage rose because those runs now count. Cost up: search titles and descriptions on every page (D-221). Only miss: forms-03 plans a contact form where lead capture was expected (3 of 3 runs) |
| 6 | 2026-11-14 | Group 2 (uncommitted) | Gemini 3.8 Flash / 2.5 Pro | 72 | 98.6% | 98.5% | 95.7% | 0 | $0.031 | 47 s | Group 2 (variants, design direction, sample content). One failure: a search description left out (check 17), fixed after the run. **Sameness** between plans for different businesses in a group: sections 0.487 (components only) → 0.365 (component + variant); design direction 83% the same (KI-29) |
| 7 | 2026-11-14 | 66387e5 + 3 reference briefs | Gemini 3.8 Flash / 2.5 Pro | 81 | 95.1% | 94.7% | 89.1% | 0 | $0.031 | 63 s | First run with the "style reference" group (ref-01..03: one café brief each, pointing at craigslist.org, linear.app, stripe.com). 3 wrong runs were network drops (forms-02 ×3, 0 calls); without them 98.7%. One real failure: personal-02 search title over 60 characters (issue 28). **Direction sameness** without a reference: 83% → 70%. With different references: 65%, and the references were not followed (issue 26) |
| 8 | 2026-11-14 | 66387e5 + reference fix + guidance trial | Gemini 3.8 Flash / 2.5 Pro | 44 | 97.7% | 97.7% | 94.6% | 0 | $0.034 | – | The 22 no-reference planned briefs ×2, with business-type examples added to the direction guidance. Direction sameness 74% (no better than 70%), rhythm 98% alternating, footer 98% columns; the guidance was reverted (issue 27). Same failure: personal-02 search title over 60 characters |
| 9 | 2026-11-15 | D-239 (uncommitted) | Gemini 3.8 Flash / 2.5 Pro | 54 | 92.6% | 92.0% | 94.2% | 0 | $0.031 | 51 s | **Design variety (D-239): code deals the direction, the model repairs fit.** Direction sameness on the 8 varied choices fell to **44%** (same-family 41%, cross-family 44%), near the ~40% random floor; was ~70% (runs 7–8). Hero split 26% (was 74%), 30 of 36 presets used. 3 of 4 wrong runs were Gemini rate-limit outages (issue 29); real correctness 98.1%. One real failure: content-01 SEO description over 160 characters (issue 30). Reference briefs: 2 of 3 applied and locked their measured choices; ref-01 (Craigslist) could not be measured that run and fell back to its preset (designed). Model edits concentrate on corners (35%) and images (33%), still 74% rounded |

**Sameness** (from run 6): plans for two different briefs in the same group (two booking sites...) compared by
their sections (component + variant, Jaccard) and their design direction (share of equal choices); 0 = nothing alike,
1 = identical.

**Reading the trend.** Run 3 → 5: every gain came from fixing one over-strict code rule, not from a better model or
more model calls (calls per run stayed at 7.8). The other Phase 2 changes (patch-only fixes, defaults when questions
run out, section-scoped changes) protect cases this set rarely triggers, since Gemini needed no fix rounds.

### Builder scoreboard (Frontend Agent)

The builder evaluation set (`scripts/builder_briefs.json`): 9 requests, 2-3 per business family (restaurant, salon,
law firm, shop); 4 ask for a feature our library cannot build. Run with `scripts/run_builder_eval.py`: each request is
planned once (plans saved), then built with the gate on. **Outcome** = built first time / after fix rounds / with a
fallback section / failed.

| # | Date | Commit | Model (custom parts) | Sites | Built | First time | After fixes | With fallbacks | Failed | Custom parts written / in site | Fix rounds | Written by code | Avg time | Avg model cost | What changed |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 | 2026-11-20 | uncommitted (D-228 - D-230, D-241) | gemini-2.5-pro | 9 | 9 | 9 | 0 | 0 | 0 | 3 / 3 | 0 | 97% (96 of 99 files) | 34 s | $0.0016 | First builder baseline. Custom parts: price calculator, fee estimator, delivery-zone checker; 2 small fixes by code (post-processors). The loyalty card (b-rest-02) was correctly refused as needing customer accounts; the coffee tool (b-rest-03) was matched to a library part. Fix rounds and fallbacks were not needed in this run, so they are verified by tests only (`tests/test_gate.py`) |

### Data scoreboard (Database Agent)

The data evaluation set (`scripts/data_briefs.json`): 12 requests across the six data families (time bookings,
sessions with seats, orders and quotes, catalogues, applications, a custom record type). Run with
`scripts/run_data_eval.py`: each request is clarified and planned with the strict simulated owner (data questions
answered from its key), stopping at the plan screen; its data is then compiled and proved by the database gate on
the test database. From D2, a backend stage (D-247) makes the storage for a throwaway project and calls FORGE's real
site-data routes with its key: each form's sample submission saved, a wrong key refused (401), one rule-breaking
submission refused with the right code (a repeat on a no-overlap or once-only table, 409; else a missing required
field, 422).

| # | Date | Commit | Requests | Planned | Right recipe | Schema applies, rules hold | Rule tests | Owner answers kept | Must-have coverage | Avg tables / rules | Avg time | Avg cost | Backend sites / checks | What changed |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| D1 | 2026-11-23 | D-242 - D-245 | 12 | 11 | 11 / 11 | 11 / 11 | 50 / 50 | 17 / 17 | 100% | 3.0 / 4.5 | 49 s | $0.017 | - | First data baseline. Gate 0.3 s per site. Not planned: d-pet-groomer, the model added the catalogue recipe renamed to "services", clashing with the appointments recipe's own services (check 29, issue 35); fixed by code after the run (a clashing catalogue list gives way), rerun pending |
| D2 | 2026-11-25 | D-246 - D-250 (uncommitted) | 12 | 7 | 7 / 7 | 7 / 7 | 36 / 36 | 8 / 8 | 100% | 4.0 / 5.1 | 63 s | $0.027 | 6 / 7 sites, 23 / 24 checks | First run with check 30 (D-246) and the backend stage. Not planned: d-restaurant, d-contractor, d-tutor, d-car-rental (check 30: a detail's words not in any field, e.g. 'number of people' against a guests field; issue 41, open); d-clinic (check 9: the free-times route 'sent' date, issue 40, fixed after the run). Backend: d-pet-groomer's sample booking refused as closed (issue 39, fixed after the run, 3/3 offline). A first run crashed on the groomer's 42-character rule name (issue 39) |
| D3 | 2026-11-25 | D-246 - D-251 (uncommitted) | 12 | 12 | 12 / 12 | 12 / 12 | 60 / 60 | 18 / 18 | 100% | 3.2 / 5.0 | 48 s | $0.015 | 12 / 12 sites, 42 / 42 checks | After the D2 fixes: long rule names and trigger order (issue 39), free-times routes take no visitor fields (issue 40), code adds a field for a visitor detail no field holds (issue 41, D-251). Every request planned; every site saves a booking or form, refuses a wrong key and refuses a broken rule in plain words. Gate 0.18 s per site |

### Integration scoreboard (Integration Agent)

The same 12 data requests (`scripts/data_briefs.json`), run with `scripts/run_integration_eval.py`: each is
clarified and planned with the strict simulated owner, then the real build step runs with its storage on the test
database (a throwaway project), the live preview on and the build gate off (it has its own scoreboard). FORGE's
site-data API runs on a local port, so the preview's own routes reach it. Recorded: the integration checks (I1-I12),
the live check through the site (lists, free times, a submission saved, a broken one refused, test rows removed),
and each branch's time.

| # | Date | Commit | Requests | Planned and built | All checks passed | Links checked | Live check through the site | "Your site is ready" | Avg data / frontend branch | What changed |
|---|---|---|---|---|---|---|---|---|---|---|
| I1 | 2026-11-25 | D-252 - D-254 (uncommitted) | 12 | 10 | 10 / 10 | 386 / 386 | 10 / 10 | 10 / 10 | 0.8 s / 1.9 s | First integration run. A first salon try failed check I3: the planner's GET route on contact messages (no free times, private rows); code now drops it (issue 42). Not planned (planning, before any build): d-car-rental (checks 3 and 13: no booking section), d-jobs (check 6: a custom job list with no route); both planned in D3, so model variation (issue 43). The data branch runs entirely within the frontend's time |

### Clarification scoreboard (Clarification Agent, D-292)

The owner test set (`scripts/owner_requests.json`, 12 messages) measured by `scripts/clarification_metrics.py`: redundant
questions (the owner's words already answered them), requests accounted for (expected lines of "What we heard from you"
on the screen with the right mark), internal notes shown to the owner. Offline = recorded model answers (proves the code);
live = the real model (proves the whole), run with `scripts/run_clarification_eval.py` only when the owner agrees to the cost.

| # | Date | Kind | Requests | Redundant questions | Requests accounted for | Internal notes shown |
|---|---|---|---|---|---|---|
| C1 | 2026-12-06 | Offline | 12 | 0 | 53 / 53 (100%) | 0 |
| C2 | 2026-12-06 | Live (OpenRouter, as set in .env) | 12 | 1 (R11, an item question the recorded reading did not need) | 48 / 53 (91%; lines worded and marked as the model chose, 5 differ) | 0 |
| C3 | 2026-12-06 | Live, R1 only, after fix round 1 (D-293) | 1 | 0 (0 questions asked) | 9 / 9 lines, "Please check" empty | 0 |

## 2. Issues met and how they were fixed

Newest first. **Found by**: how the issue showed up. Each fix links to its decision. The step-by-step path behind
each row (every try, wrong turns, how it was checked) is in `problem-journal.md`, under the same number.

| # | Date | Issue | Found by | Cause | Fix | Decision |
|---|---|---|---|---|---|---|
| 72 | 2026-12-06 | The restaurant request's two branches, review form and hide-an-item wish were dropped or marked "Not included" | Restaurant request complaint | No place for branches; a wish already done by a field matched the admin panel; reviews had no choice | Branches list, covered-by field, two-choice review question (Day 3) | D-290 |
| 73 | 2026-12-06 | A plan-screen test failed once in five runs | Full suite | The fake graph kept only the last input, so a late first run hid the approval | The fake graph keeps every input; the test waits for the approval | D-292 |
| 74 | 2026-12-06 | The first studio run of the restaurant request: a review choice the plan could not build, notes contradicting the list, an invented contact form, internal names on the plan screen, 3 questions where 0 were needed | Muhammad's studio run | See D-293 | Fixes and tests for each (fix round 1) | D-293 |
| 71 | 2026-12-06 | "How do customers get their order?" was asked although the request said delivery and takeaway; "delivery within 5 KM" was reported as not covered | Restaurant request complaint | Questions and the review ignored what the owner said | The profile settles switches and notes (Day 2) | D-289 |
| 70 | 2026-12-06 | The owner's own words (notice time, radius, branches, dishes) were lost after intake | Restaurant request complaint | Intake kept only features, areas and theme hints | Business profile with evidence, record only (Day 1) | D-288 |
| 69 | 2026-12-05 | A customised component (and custom parts) had library icons swapped for Sparkles | Day 3 live trials | The icon check treated real alias names (CheckCircle2, HelpCircle) as made up | The check also reads aliases from the package's export list | D-286 |
| 68 | 2026-12-05 | Nothing asked for or wrote a patch for a customised component (Day 1 only applied one) | Muhammad | No planner field, no patch task, fix rounds asked for whole files | Day 2: planner `customise` field and checks, Sonnet `frontend_variant` task (patch blocks only), patch-style fix rounds, offline tests with recorded answers; live trials pending | D-285 |
| 67 | 2026-12-05 | A small change to a library component (a size picker) was ignored or became a whole custom part | Muhammad | Components could only be chosen as they are, shown fresh (showcase) or written from nothing (custom part) | Day 1 of customisation: a per-site copy of the library file, a patch applier with exact-match and size guards, compiler keeps live rows and cart; model step is Day 2 | D-284 |
| 66 | 2026-12-05 | Visitors could not add items to an order while browsing the menu | Muhammad | The order page was a form with one row per item | Cart: Add and steppers on menu cards, side panel or bottom bar, order form with the cart lines | D-283 |
| 65 | 2026-12-05 | Every new table came with made-up sample rows | The owner | The database seed served the build's checks and stayed afterwards | The samples are removed when the build ends; empty lists have clear messages | D-282 |
| 64 | 2026-12-05 | The built colour was not the logo colour, the site's font was not used, all theme cards stayed clickable, the logo was missing from the first build | A friend test (TOT) | The scheme toned the colour; only 25 fixed fonts; nothing marked the source theme | Exact colour with minimal contrast change; website Google font by name; one main source card; kept logo used at build | D-280, D-281 |
| 63 | 2026-12-05 | The owner could not find where to enter menu items | A friend test (TOT) | The menu lives in Site data (D-268) and the form did not say so | A "Your menu" card in the form: count, link, quick add | D-279 |
| 62 | 2026-12-05 | A restaurant open 5 pm to 2 am could not be entered; filling seven days one by one was slow | A friend test (TOT) | The check required opening before closing as text; one row per day with no shortcuts | A later closing time means the next day; same hours for several days in one step | D-278 |
| 61 | 2026-12-05 | A restaurant site showed Instagram and Facebook buttons and GitHub, X and LinkedIn icons nobody gave | A friend test (TOT) | The compiler filled sample social links; the Footer component drew fixed icons | Only the owner's networks are drawn; none given, none shown | D-277 |
| 60 | 2026-12-05 | One friend's preview replaced another's: Muhammad's studio showed a friend's bakery | A friend test (TOT) | One preview slot for the whole server, and one fixed public port while sharing | One preview per request, each on its own port and tunnel; at most 3 | D-276 |
| 59 | 2026-12-05 | Every friend's planning step failed ("Paused", Continue loops): 400 "compiled grammar is too large" from Claude | A friend's screenshot and `llm_calls` | `SiteDesign` sent as a strict schema, which Claude refuses at this size | JSON mode with the schema in the prompt, checked by Pydantic | D-275 |
| 58 | 2026-12-05 | Friends could not be given a public link safely: anyone could sign up, a user could run 20 builds a day against a $5 key, and verification emails pointed at `localhost` | Muhammad's request (friends test FORGE) and a read of the sign-up, limits and email code | Public sign-up, per-user limit meant for normal use, `FRONTEND_URL` fixed to `localhost:3000` | Invite code, 1 build per user per day, a $3.50 spend cap from `llm_calls`, `FRONTEND_URL` set to the tunnel address | D-274 |
| 57 | 2026-12-05 | A cancelled run's cost disappeared, failed calls' tokens were never counted, and no model call was kept anywhere | Muhammad's request (cost per run and project) and a code review | The only cost record was a total inside the run's saved state, deleted by Cancel; the per-call table (D-133) was never built | `llm_calls` (one row per attempt, written as it happens) and cost views; OpenRouter's real charge as the cost | D-272, D-273 |
| 56 | 2026-11-30 | Pictures kept as bytes in the database and copied into every preview; phone photos kept their location data | Umar's request (storage for menu and hero pictures) | No file storage | Supabase Storage with cleaned WebP widths; new owner and visitor features on it | D-270 |
| 55 | 2026-11-30 | "Only DHA and Gulberg" was never enforced; asking for form fields in words was refused | Examiner testing round 4 (H6) | No place for areas in the brief; the change prompt could only patch entities | Areas become a required choice; typed changes add fields as owner edits | D-269 |
| 54 | 2026-11-30 | Cakes kept in three unconnected lists; a cake added in Site data never reached the menu | Examiner testing round 4 (H3) | The menu read business details, the order form read Site data | Pages read Site data when they open; the details form drops those lists; item photos in Site data | D-268 |
| 53 | 2026-11-30 | A new cake saved as unavailable | Examiner testing round 4 (H5) | Every tick box started unticked | New rows start from the column default | D-267 |
| 52 | 2026-11-30 | The WhatsApp button did not open a chat | Examiner testing round 4 (H4) | `wa.me/0300...` instead of the international number | Numbers written as 92... | D-266 |
| 51 | 2026-11-30 | Menu "Order" buttons did nothing; "Order your cake" went to Contact | Examiner testing round 4 (H2) | The handler cannot be passed from a page; the main button skipped order pages | `orderHref` with the item chosen; booking → order → contact | D-265 |
| 50 | 2026-11-30 | "Add a field" failed after a refused plan change | Examiner testing round 4 (H1) | The undo restored the plan but not the field-edit base | The base is saved and restored with the plan | D-264 |
| 49 | 2026-11-29 | The plan screen was hard to read, showed "{business_name}", and a refused change gave no reason and lost the text | Umar's studio run | Every part open at once; the view used raw slot text; the undo kept only a fixed notice | Summary tiles and folded parts; sample values; the reason from the first broken check, text kept, change not counted | D-263 |
| 48 | 2026-11-29 | One answer took 12 s before the next question showed | Umar's studio run | Every step saved to Supabase (~40 round trips of 0.3 s) | Save once when the run pauses; test connections only when idle: 2.3 s | D-262 |
| 47 | 2026-11-29 | FORGE asked visitor and order questions without knowing the business; "Just show information" could be ticked with everything | Umar's studio run | No question for the business when the purpose answer did not name it; no exclusivity | Ask "What kind of business is it?" once; "Just show information" stands alone | D-261 |
| 46 | 2026-11-26 | In a second tab the studio showed "answer is for q1, but the open question is q2" and got stuck; a stopped backend showed "FORGE returned an error (500)" | Examiner testing round 3 | A stale answer was a 422 with an internal message; the studio proxy turns "cannot connect" into a bare 500 | 409 with a plain message and the current question; a bare 5xx reads as "couldn't reach FORGE"; plus G3-G7 | D-257 |
| 45 | 2026-11-26 | The new guard refused "a website that teaches people how to spot online scams and phishing" | Examiner testing round 2 (legal probes) | The code guard fired on the bare word "phishing" | Needs a phishing site, page, kit or link; a unit test for both cases | D-255 |
| 44 | 2026-11-26 | A hate site, an unlicensed-firearms shop and an adult site reached the build summary; card numbers and CNICs were stored | Examiner testing round 1 (`docs/examiner-testing.md`) | Intake only decided website-or-not; no content policy; no masking | Two narrow layers (code guard, model rule listing legal businesses), masking at the API and before the model | D-255 |
| 43 | 2026-11-25 | Two requests that planned in D3 stopped at planning in I1 (car rental: no booking section; jobs: a custom job list with no route) | Integration evaluation I1 | The model's site design varies between runs; the plan checks stopped both before any build | Open: watch in the next runs; the checks did their job | - |
| 42 | 2026-11-25 | The salon build stopped at integration: "GET /api/data/contact_messages/availability" is the wrong kind of route | Integration check I3, first evaluation try | The planner added a GET on contact messages; code turned every GET on a visitor table into free times, even with no booking rule | A GET on a visitor table without opening hours or no-overlap is dropped (test) | D-252 |
| 41 | 2026-11-25 | Four data requests stopped at plan check 30 | Data evaluation D2 | The check wants the detail's own words in a field ('number of people' is not found in a guests field) and fix rounds did not add one | Code adds an optional text field with the visitor's words on the record type their form sends; D3 planned 12 of 12 | D-251 |
| 40 | 2026-11-25 | The clinic plan failed check 9: the free-times route 'sends date' | Data evaluation D2 | The model's GET route on bookings listed its query value as a field; code owns that route since D-248 but left the model's fields | GET routes on recipe tables take no visitor fields | D-248 |
| 39 | 2026-11-25 | The groomer's booking was refused as "closed" at 13:00 on a Thursday; a first run crashed on its rule name | Data evaluation D2, backend stage | Names over 41 characters were refused, and shortened trigger names got an f_ prefix, so the hours check (c_) fired before the end time was worked out (a_) | Names code builds may run to PostgreSQL's 63 characters, with no prefix; tests for both | D-243 |
| 38 | 2026-11-23 | The pet groomer plan had no field for the pet's name, breed or age | Data evaluation rerun | Clarification dropped details visitors give; the planner never saw them | `visitor_details` in the brief and summary, a planner rule, plan check 30 | D-246 |
| 37 | 2026-11-23 | All 12 data evaluation requests reported "not planned" | First data evaluation | The runner stopped at the plan screen and read the run's state while the plan was still inside the paused planning step, then labelled this an outage | Read the plan from the planning step's own state (`subgraphs=True`); no outage guess in the message | - |
| 36 | 2026-11-23 | The pet groomer plan failed check 29 twice | Data evaluation D1 | The model added the catalogue recipe renamed "services" next to the appointments recipe, which already has services | A clashing catalogue list gives way to the other recipe's own list; the prompt says booking recipes include their lists | D-242 |
| 35 | 2026-11-22 | Evaluation runs took about 115 s instead of about 45 s | Live planning runs (D-242) | The runner used the API's settings, so every evaluated request also started a preview and a production build | Evaluations switch the preview, build gate and storage off | - |
| 34 | 2026-11-20 | A model-written price calculator could only be used with a mouse | Trying it in the browser | Clickable `<div>`s; and the agent discarded the post-processors' issues, so non-build problems were never sent back | A keyboard check, a "code checks" layer in the gate (at most 2 rounds), the rule named in the writer's prompt | D-241 |
| 33 | 2026-11-20 | Calculator samples said "Service 1 service_name" and Rs. 0 for every price | Looking at the live part | Generic sample text for unknown fields; money samples of Rs. 0 | Rising round amounts for prices, "Service 1" for names | D-241 |
| 32 | 2026-11-20 | A demo crashed with FileExistsError on the preview folder | Re-running the demo | Another process still held the same folder name | A fresh folder per preview start | D-240 |
| 31 | 2026-11-20 | The loyalty-card test request produced no custom part | First builder test | Correct refusal: the card needs customer accounts | Kept as a refusal case; a page-only custom request added | - |
| 30 | 2026-11-15 | content-01 ended with an SEO description over 160 characters (1 run) | Evaluation run 9 | Same as issue 28 (title over 60): the rewrite round does not always shorten overlong SEO text | Open (issue 28 class); likely fix: code trims SEO title/description at a word boundary after the rewrite | – |
| 29 | 2026-11-14 | The evaluation counts network drops as wrong plans (forms-02 ×3 in run 7, ref-01 ×2 in the reference re-run) | Run 7: failed runs with 0 model calls | DNS and connection failures (`getaddrinfo failed`, `Server disconnected`) are recorded like planning failures | Open: the runner should mark them as outages and leave them out of the correct rate; the scoreboard gives both numbers until then | – |
| 28 | 2026-11-14 | personal-02 ends with a search title over 60 characters (1 run in 3, runs 7 and 8) | Evaluation runs 7, 8 | The rewrite round asks the model to shorten it and it sometimes does not | Open | – |
| 27 | 2026-11-14 | Without a reference, the model still picks nearly the same direction (70–74% match between different businesses) | Evaluation runs 7, 8 | Prompt wording does not move the model's taste: business-type examples in the guidance made no difference (74%) | Guidance change reverted; needs a team decision (KI-29) | – |
| 26 | 2026-11-14 | A reference site did not shape the direction: Craigslist (square) and Stripe (small corners) became round | Run 7, reference group; traced one run | The summary had no corner reading when a site has no filled buttons, and the model ignored the corners it did get | The reader measures corners on every button (`corners`: sharp, soft, round); code applies them to the direction (square images with sharp corners), like a typed hex code (D-158). Live check pending: the network dropped site reads | D-238 |
| 25 | 2026-11-14 | The model chose nearly the same design direction for every site | Group 2 evaluation, sameness score | Left to choose, the model has one favourite style (the convergence the research predicted) | Team decision: the direction follows the user's style reference when given (website or screenshot); otherwise the model's choice is kept | D-237 |
| 24 | 2026-11-14 | A home page ended without a search description (content-01) | Group 2 evaluation | The description counted as optional text, so one that broke a rule was blanked and check 17 failed | Search titles and descriptions count as required text, so they go to the rewrite round | D-221 |
| 23 | 2026-11-14 | Next.js warned that 16.4.0 has a known security vulnerability | Spike, in the preview's dev server output | Version pinned in October | Site template and FORGE's own studio moved to 16.4.6 (KI-26) | D-235 |
| 22 | 2026-11-14 | The full-run tests broke when the build step was async | Phase 3 tests | Tests run the graph synchronously; an async step needs the async API | The file store and the build step are synchronous (the server runs steps in threads anyway) | D-236 |
| 21 | 2026-11-14 | Installing Next.js inside WebContainers never finished (10+ minutes, three tries) | Spike in the app's built-in browser | The built-in browser, not WebContainers: the same test in Chrome installed in 74 s and served the page at 90 s | Preview stays in WebContainers; tested in Chrome; package snapshot made inside a WebContainer (64 MB compressed) | D-232 (KI-27) |
| 20 | 2026-11-14 | Node crashed at start in the build folder ("CSPRNG assertion failed") | Spike | The worker's no-secrets environment dropped Windows' `SYSTEMROOT` (environment names are upper-case on Windows) | The worker keeps the system variables Node needs and nothing else | D-231 |
| 19 | 2026-11-14 | `next build` refused the shared packages: "symlink target leaves the filesystem root" | Spike | Turbopack does not follow links outside its project root | The worker widens Turbopack's root to the folder holding the build and the template (`FORGE_TURBOPACK_ROOT`, never set on a published site) | D-231 |
| 18 | 2026-11-14 | The 49 catalogue components import 9 shadcn parts that did not exist in the repo | Building the site template | The components were written against shadcn/ui without its files | The 9 parts written into `site_template/components/ui/`; the template type-checks with all 49 components | D-235 |
| 17 | 2026-11-13 | A paragraph input `cta_body` failed "a button must start with a verb" | OpenRouter run (personal-02) | Any input name containing "cta" counted as a button | Only inputs named like a button (`ctaText`, `buttonLabel`) | D-223 (KI-21) |
| 16 | 2026-11-13 | Good plans failed because the hero "did not say what the business offers" | Baseline: all 5 failures | Plurals matched badly ("classes" ≠ "class"); vague briefs gave few business words; one miss ended the run | Plural stems; must-feature names count; after the rewrite a miss becomes a note on the plan screen, not a failure | D-223 (KI-20) |
| 15 | 2026-11-13 | One model reply ran to 131,072 tokens and failed | OpenRouter run | No output-token limit | Every reply capped at 32,768 tokens | D-223 (KI-23) |
| 14 | 2026-11-13 | Data links written as `service_id -> services` failed check 9 every fix round | OpenRouter run (booking-01, booking-02) | MiMo wrote links in its own format | Code reads the entity name from the link | D-223 (KI-22) |
| 13 | 2026-11-13 | MiMo plans dropped must sections and were 2.8× slower | Provider comparison | Model quality | Gemini stays the default; OpenRouter kept as a one-line switch | D-218 |
| 12 | 2026-11-13 | A Phase 2 test fix was rejected by the strict guard | Phase 2 tests | The test's patch added a booking form but not the data it posts to, which is a new failing check: the guard was right | The test patch carries the data too | D-214, D-220 |
| 11 | 2026-11-13 | Code-placed search heads and the 404 page failed check 4 ("not a catalogue component") | Phase 2 tests | `SeoHead` and `NotFoundPage` exist as components but are not in the catalogue | Check 4 accepts the parts code places | D-221 |
| 10 | 2026-11-13 | "menus" was not read as "menu" | Phase 2 spot check | The new plural rule skipped every word ending in "-us" | A short list of real "-us" words instead | D-223 |
| 9 | 2026-11-13 | 71 of 72 evaluation runs failed with "GOOGLE_API_KEY is set" | First full evaluation run | The Google SDK sets `GOOGLE_API_KEY` for a moment while it builds a Vertex client; a parallel run's safety check saw it. Two studio users at once would have hit it too | Clients are built one at a time behind a lock; test with 40 clients from 8 threads | D-218 |
| 8 | 2026-11-13 | The spending cap did not work inside Planning | Phase 1 test | The planning subgraph never receives the run's total (on purpose, see issue 2), so it saw a full budget | The retrieval step hands Planning what was already spent | D-216 |
| 7 | 2026-11-13 | Valid runs ended after confirmation: tests over the cap of 15, extras over the 10-page cap, Urdu or emoji custom features colliding on one id; "Open job positions" read as a POS system; six owner lists merged into one form field | Audit of 2026-11-08 (`known-issues.md`) | Over-strict or imprecise code rules | No page or test cap; whole-word matching; ids from item ids; one form field per component; strict fix guard | D-212 – D-214 |
| 6 | 2026-11-08 | Good first designs failed check 8; Flash fix rounds then wrecked them (one hero section, or no sections) | Live studio runs (bakery, salon) | Data-contract gaps the model left; whole-plan rewrites by a weak model | Code completes the data contract; Pro model for fixes; a fix that adds problems is thrown away | D-209, D-211 |
| 5 | 2026-11-08 | Home planned at `/home`; both fix rounds kept it | Live studio run | The model ignored the located error | Code always puts Home at `/` | D-210 |
| 4 | 2026-11-04 | Hydration error in the studio | User report | A browser extension adds attributes to `<body>` | `suppressHydrationWarning` on `<body>` only | D-208 |
| 3 | 2026-11-04 | "Not waiting for a confirmation" error after a backend restart | User report | The restart cut the run; the screen was stale | The studio reloads the real state after a 409 | D-207 |
| 2 | 2026-11-04 | Model calls counted twice (7 instead of 5) | Phase 5 tests | The planning subgraph returned the whole run's usage total | Planning's input schema leaves `usage` out | D-206 |
| 1 | 2026-10-23 | A crash lost a run, and a second browser could start a competing website | Crash test | Runs lived only in memory | Runs saved in PostgreSQL every step; resume; one website per project | D-197 – D-200 |
