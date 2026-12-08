# FORGE problem journal

How each problem was worked through, **step by step**, including the wrong turns. `progress.md` section 2 has
the one-line summary of every issue (same numbers); this file keeps the iterations behind it: what we saw, what
we tried, what each try showed, and how the fix was checked. Newest first. Decisions are in `decision-log.md`.

Each entry:
- **Symptom**: what showed up and where.
- **Steps**: each try and what it showed.
- **Fix**: what was changed.
- **Checked**: how we know it works.
- **Status**: fixed, or what is still open.

---

## Lessons so far

1. **Trace before fixing.** Issue 26 was first blamed on the wrong line of code; one traced run showed the real cause.
2. **Measured facts go in code, not in the prompt.** The model ignored a reference's corners (issue 26) and a
   wrong Home route (issue 5) even when told; code applying the fact works every time (D-158, D-210, D-238).
3. **Prompt wording does not change the model's taste.** Business-type examples left the design direction just as
   alike (issue 27). Variety has to come from the user (D-237) or from code.
4. **Keep outages apart from results.** Network drops made runs look wrong (issue 29); check the error before
   counting a failure.
5. **Check the size of a diff.** A 3-brief addition showed as 546 changed lines (issue 26, step 2): the file had
   been rewritten in another format. Small change, small diff.
6. **The environment can be the bug.** WebContainers looked broken until the same test ran in Chrome (issue 21);
   Node crashed because a Windows variable was filtered out (issue 20).

---

## 92. "Status updates from a dashboard" and "order tracking" were told as not included
**Symptom** The restaurant test listed both under "Not included", with the reasons "a separate admin panel is not built" and "order tracking is not available". The owner does change the status of orders in the FORGE dashboard.
**Steps**
1. Read the unsupported list: "manage orders in a dashboard" was a phrase of the admin-panel entry, and "track my order" and "order status page" sat in one entry with stock counts and live delivery.
2. Read the prompts: no text said the owner dashboard exists, so the model could only match the cannot list or make a special feature.
3. Wrote one sheet (gives, half, cannot), fixed the two entries and let a request for exactly what FORGE gives be "covered".
**Fix** D-311. **Checked** `tests/test_capability_sheet.py` (19 tests, several business types); a paid run on the restaurant prompt is still to do.
**Status** Fixed offline. The status steps themselves are still fixed per record type (KI-70).

## 53. The hide-an-item wish was never recognised as covered
**Symptom** In the live run the wish "make a menu item unavailable" became a custom feature, not "already covered by the Available field".
**Cause** Not the prompt: the model named a real field (`catalogue_items.available`), but that field belongs to the order recipe, and the order form was only added after the question "how do visitors order?", so the check ran too early, said no, and the item was settled as custom for good.
**Fix** Facts about delivery or pick-up put the order form on the site first (and make that question unnecessary), so the check sees the field.
**Checked** The recorded restaurant request, with the live model's own field name, ends covered; no questions.

## 52. A test that passed four times out of five
**Symptom** `test_the_plan_screen_is_approved_or_changed_through_its_own_route` failed about once in five runs, alone or in the suite.
**Cause** Not the order of tests: the fake graph kept only the last input per thread, and the first run's background task could finish after the approval was sent, so the approval was overwritten.
**Fix** The fake graph keeps every input and the test waits until the approval reached the run before it checks. Not skipped or loosened.
**Checked** 10 runs in a row, all passed.

## 51. A customised component had its icons swapped
**Symptom** In the live trials a patched banner, FAQ and footer showed a different icon (Sparkles) where the library had CheckCircle2, HelpCircle and others, and the writer was blamed (D-285 prompt line did not stop it).
**Cause** Not the model: the code check that finds made-up icon names read only `declare const` names from lucide's type file, and real older names (CheckCircle2, HelpCircle) are exported only as aliases, so it called them unknown and replaced them. It hit custom parts the same way.
**Tried** Reading the model's diffs first (the swap was not in its blocks), then the bytes of the check; a first fix had a backspace character in its regex from my own escaping, found by disassembling the function.
**Fix** `lucide_icons()` also reads the `X as Y` names of the export list; test `test_old_lucide_names_that_still_work_are_not_swapped`.
**Checked** 35 tests in postprocess, variant writer, gate and custom writer. The live trials were not repeated (no new paid call).

## 50. Nobody wrote the patch
**Symptom** Day 1 could apply and check a patch, but no planner asked for one and no model wrote one.
**Cause** The model-facing schema had no customise field, the gateway had no patch task, and the gate's fix rounds still asked for whole files.
**Tried** (1) a first fix-round test with a 2-line component failed: the size guard (rightly) called a 1-line change in a 2-line file too big, so the test file needed a realistic size. (2) A real menu patch used a size list as a string and failed the type check; the extra prop type `string[]` was added on Day 1.
**Fix** `frontend_variant` task and `call_text`, `variant_writer.py`, planner field and prompt, plan checks, patch-style fix rounds, agent wiring (D-285).
**Checked** `tests/test_variant_writer.py` (fake model answers: good patch, anchor missing, anchor twice, too big, forbidden code, CANNOT, spending limit, patch fix round, fallback, four unplanned requests) and a real type check and build of all four unplanned requests in one site. No paid call made.

## 49. A small change to a library part had no way in
**Symptom** A customer wanting sizes on the menu got the standard menu, or a whole new part written from nothing.

**Steps**
1. Library components have a fixed props list and a few pre-written layouts, so the planner can only choose between them.
2. The showcase and custom-part writers rewrite a whole file, which costs about twice a patch and drifts from the library.
3. While building the check, the first real patch of the menu failed the type check: its extra `sizes` prop was declared as a string but used as a list. The gate caught it; the extra-prop types now include `string[]`.
4. A model-written copy cannot use the library's own imports (the cart) under today's import check, so a variant may keep the imports its library file had.

**Fix** D-284 (Day 1).

## 48. The order page was a plain form
**Symptom** Visitors wanted to keep adding items while scrolling the menu; the site gave a form with a dropdown row per item.

**Steps**
1. The order form's items come from the orders recipe (`order_items`: item, quantity), so the server needs no change.
2. The menu and the form are separate components on separate pages, so the cart has to live in the browser and be shared by both.
3. The menu shows the page's own sample text when its table is empty (D-282), and those samples have no real ids, so the form matches cart lines to menu rows by name.

**Fix** D-283.

**Checked** `test_frontend_compiler.py` (wiring, key per site, no cart without both parts, cart arithmetic with no price), `test_frontend_typecheck.py` (a restaurant with the cart type checks), `test_site_data.py` (empty order refused). **Status** Fixed; look at it in a browser on the PC.

---

## 47. Sample rows in every table
**Symptom** Each new site's tables held made-up rows the owner had to delete.

**Steps**
1. `seed.py` writes sample rows; the database gate, the backend gate and the live integration check all use them (a booking needs a service and a staff member to point at), so they cannot simply be skipped.
2. The rows were never removed after the build.

**Fix** D-282: keep them for the build's checks, then delete them (`_drop_samples`); give forms and pages clear behaviour with empty lists.

**Checked** `test_owner_data.py` (the lists are empty after the build step); other related tests run on the PC. **Status** Fixed for new sites.

---

## 46. The brand colour, font and logo did not reach the built site
**Symptom** Friend test (TOT): primary #904a41 although the logo colour was given; the site's font absent; all three theme cards still clickable; logo missing from the navbar until details were applied.

**Steps**
1. The source theme used Material's "fidelity" scheme, which tones the seed, so the final primary was not the colour given.
2. Fonts came only from 25 fixed pairs; the website's real font was never named.
3. The picker showed three equal cards, and a pick kept from an older screen could outlive a new source.
4. The kept logo is stored apart from the build, so the first build never read it.

**Fix** D-280 and D-281.

**Checked** `test_theming.py` (exact colour kept when contrast allows, minimal change when not, font by name, fallback), `test_content_apply.py` (logo in the first build). **Status** Fixed; the card is still to be looked at on the PC.

---

## 45. The owner could not find where to enter the menu
**Symptom** A restaurant owner (friend test) looked through the business details form and found no place for menu items.

**Steps**
1. The menu is a list of things for sale; since D-268 it is kept in Site data and the form stops asking for it.
2. The form said only "Services, staff and opening times your site stores are managed on the Site data page", which names nothing the owner looks for.

**Fix** D-279: a "Your menu" card (real list name) with the number of saved items, a button to Site data and a quick add through the same endpoint.

**Checked** `test_business_details_api.py`: the answer lists the table with its count, another user gets 404, a quick add raises the count. **Status** Fixed.

---

## 44. Opening hours: 5 pm to 2 am refused, and seven rows to fill
**Symptom** The details form refused a restaurant open 5 pm to 2 am; entering each day alone was slow (screenshot from the friend test).

**Steps**
1. `form_handler._hours` required `opens < closes` as text, so 17:00 to 02:00 failed.
2. The same one-day idea was in the hours block's Open Now badge (`currentMinutes >= open && < close`).
3. Booking hours are a different thing: a table in Site data checked by a generated database rule that needs the booking to end the same day. Changing it means new generated rules, so it was left alone (KI-48).

**Fix** D-278: a later closing time means the next day; the block and its badge understand it; one hours pair with day-group buttons in the form.

**Checked** Tests for the check and the displayed hours; run on the PC: see the worklog. **Status** Fixed once the tests pass.

---

## 43. The built restaurant site showed social icons nobody gave
**Symptom** TOT showed a "Follow Us Online" block with Instagram and Facebook, and GitHub, X and LinkedIn icons in the footer.

**Steps**
1. The built `app/contact/page.tsx` held `instagram.com/` and `facebook.com/`: the compiler's `SOCIAL` sample was used when the owner gave none.
2. The footer icons were not props at all: `components/Footer.tsx` had three fixed links written in the component.

**Fix** D-277: no sample links; the footer and the bar draw only the networks the owner gave.

**Checked** Two compiler tests (none given, one given); run on the PC: see the worklog. **Status** Fixed once the tests pass.

---

## 42. One friend's preview showed in Muhammad's studio
**Symptom** Muhammad's TOT studio showed a friend's bakery site.

**Steps**
1. `preview.start` begins with `stop_all()`, so one preview exists for the whole server.
2. While sharing, every preview used the fixed port 3100 behind one tunnel, so an open studio showed whichever site held the port.
3. A preview reads site data with the key of the request that started it, so a wrong preview could read the wrong data. Saved projects and Site data are per project and owner; nothing there mixed.

**Fix** D-276: one preview per request on its own port and its own tunnel; at most 3 (oldest stopped, restarted when its owner opens the studio).

**Checked** Three tests with a fake dev server. **Status** Fixed once the tests pass; the live app has not been restarted.

---

## 41. Planning failed for every friend: the schema was too big for Claude
**Symptom** The studio showed Paused, Continue, and went back to Paused (Plan step). The backend log said `OpenAIInvalidRequestError: Error code: 400 - Provider returned error`, with no reason.

**Steps**
1. `llm_calls` showed every `design_site` call failing with cost 0, Sonnet 5.5 and then Opus 5.5, while clarification (GPT-6 Luna) worked. The key was fine ($4.998 left) and a plain Sonnet call worked.
2. A small schema worked; the real `SiteDesign` did not. The error body (inside the exception, not in the log) said: The compiled grammar is too large.
3. Forced tool call: refused (tool_choice type tool not supported). Non-strict json_schema: same grammar error. JSON mode with the schema in the prompt: returned a valid SiteDesign.

**Fix** D-275 (JSON mode + schema in the prompt for Claude on OpenRouter; corrective retry as before).

**Checked** `call_structured('planning', SiteDesign, ...)` returns a SiteDesign; 51 gateway tests pass. Not yet checked: a full build by a friend.

**Status** Fixed; the provider's error text is still not in the log (the log shows only 'Provider returned error').

---

## 40. Sharing FORGE with friends needed a gate, a cost cap and a link that works
**Symptom** Muhammad wanted friends to try FORGE from his PC and report flaws, with an OpenRouter key that has a $5
cap that does not reset.

**Steps**
1. **Read the request path.** The browser calls the studio (3000); Next.js forwards `/api` to the backend on
   127.0.0.1:8000. One public address is enough, with no CORS. The browser only gets `NEXT_PUBLIC_BACKEND_URL`; model
   keys, the Supabase service key, JWT secrets and the mail password stay in the backend `.env`, which git ignores.
2. **Read the limits.** 20 builds per user per day and 300 per day for the app: at 15 to 30 cents a build, one person
   could spend the whole key. Anyone with the link could create an account.
3. **Tools.** `cloudflared` was not installed (`winget install Cloudflare.cloudflared`; a new PATH is needed in the
   running shell). `scripts/share.py` (D-256) then gave the studio address.
4. **Verification emails** use `FRONTEND_URL`, which was `localhost:3000`: friends could not have verified. Set to the
   tunnel address once it was up, and the backend restarted.
5. **A wrong turn.** Stopping the backend by process id left its auto-reload parent and worker alive, both still
   holding port 8000 beside the new server (two listeners). Both old processes were stopped by id; one remained.
6. **First real build failed (500).** The spend-cap query ran on the request's session and started its transaction, so
   `start_request`'s `session.begin()` raised "A transaction is already begun". The per-user count had already been
   taken, so Muhammad's next try said "limit reached (867 minutes)". Fix: the cap query uses its own connection (as
   `limits.take` does). `LIMIT_EXEMPT_USER_IDS` (owner account) skips only the per-user limit.

**Fix** D-274: invite code at sign-up, 1 build per user per day, 12 per day, 15 sign-ups per day, a $3.50 spend cap
from `llm_calls`, `FRONTEND_URL` at the tunnel; `docs/friends-note.md` for the testers.

**Checked** The public address opens the sign-up page; a wrong invite code gets 403; the total-cost query returns 0.0
from the database. Not yet checked: a full build by a friend through the tunnel, and the cap refusing at the limit.

**Status** Fixed for a short test; open limits in KI-46.

---

## 39. Cost was not kept for each model call, and was lost on Cancel
**Symptom** Muhammad asked for the cost, model, provider and tokens of every run, finished or cancelled, in the
database. Only one total per run existed, inside the run's saved LangGraph state.

**Steps**
1. **Look first.** The gateway counted tokens and priced them from `PRICES`; the total went into `UsageSummary`.
   Three gaps: Cancel deletes the saved state (and the total with it); a greeting's request row and state are
   deleted; when a call raised, the tokens it already spent were thrown away. The "LLM calls table" that
   `UsageSummary` and the gateway header promised (D-133) was never built.
2. **Provider.** The Claude and Vertex keys stopped working, so OpenRouter came back (removed in D-258). A read-only
   check of the key: 436 models, a $5 cap, Sonnet and Opus answered test calls. OpenRouter returns the real charge
   with every reply, read through LangChain's `response_metadata["token_usage"]["cost"]` (checked with a fake HTTP
   transport before relying on it). Models per task: Luna for clarification, Sonnet for the rest (D-272).
3. **One record per attempt.** `_invoke_once` builds a `CallRecord` and, in `finally`, adds it to the call's usage
   and hands it to the run's recorder, so retries, fallbacks and failures are all kept.
   - A test caught a real bug: the parallel custom-part calls ran in a thread pool that did not carry the run's
     context, so their records would have had no recorder. First fix copied the context inside the worker thread,
     which copies the wrong (empty) context; the test still failed. The context is now copied in the caller.
4. **Database.** Migration 0012: `llm_calls` with no foreign keys (cost must outlive a cancel or a deleted
   project) and three views. Tested up and down on a local PostgreSQL 16; the constraint names first came out
   doubled (`ck_llm_calls_ck_llm_calls_...`) because of the naming convention, fixed.
5. **Wiring.** One place runs every graph step (`routes/requests._run`): it looks up the request's project and owner,
   wraps the run in `gateway.recording()`, and waits for the writes before answering. A test with LangGraph's
   `astream` confirmed the sync steps (worker threads) see the recorder.

**Result** A cancelled run and a forgotten greeting keep their rows; `GET /api/projects/{id}/costs` shows the total
and each run; a deleted project's cost stays for its owner; a broken database never stops a run.

**Status** Built and tested in the cloud copy (2026-12-05). Waiting: copy to `D:\FYP\FORGE-1`, migration 0012 on
Supabase (approved), and the first real OpenRouter run.

---

## 38. Every site showed sample content (the business details form)
**Symptom** Sites were built with "Your Salon", stock photos, "Sample service name 1" and a dummy phone number. The
plan already listed the details each site needs, but `agents/content_merge/` was an empty stub.

**Steps**
1. **Plan** (`reports/FORGE business details plan.md`, approved 2026-11-28): a form from the site's own list;
   values stored apart from the agents; code puts them into the pages.
2. **Day 1:** tables, checks, API. Found the body-size guard would have cut every picture upload at 64 KB (it gave
   the image limit only to paths ending `/image`); fixed with a test.
3. **Day 2, the injection.** The compiler already looks every value up by content key, so the owner's values only
   had to win over the samples. Three spots ignored values entirely: images (always stock photos), list prices
   (always made up) and the navbar logo (always left out). Each now prefers the owner's value.
   - First test: the apply step failed the environment check (I12): sites built before the Integration Agent have
     no `.env.example`. The injector now supplies FORGE's own fixed file.
   - The rebuild must keep the stock photos the owner didn't replace; they are chosen from the business type and
     request id, so the Frontend Agent now saves the business type in `forge/build.json`.
4. **Result:** a salon site with the owner's name, logo and services passes the integration checks and the
   production build; applying calls no model (a test makes the model gateway fail).

**Status** In progress: days 1-2 of 4. Next: the studio page.

---

## 37. The studio under an examiner's hands
**Symptom** Round 3 of examiner testing (`docs/examiner-testing.md`): the studio held up (limits, empty input,
double clicks, refresh, signing out mid-build), but a second tab showed a developer's message and got stuck; a
stopped backend showed "FORGE returned an error (500)"; a refresh showed an empty request box for ~10 s; the API took
a request of spaces; planning waited 2 minutes in silence; "Site data" contradicted itself without storage.

**Steps**
1. Tested by hand in the studio, plus direct API calls where an examiner could skip the UI.
2. Traced R2: the studio's Next.js proxy turns "cannot connect" into a 500 with no FORGE body, so the client's
   friendly network message never showed. The same 500 had appeared, untraced, earlier in the round.
3. Fixes G1-G7 (D-257). G1's first test failed with a 500: the route built the question model before comparing
   ids, and the test's fake screen lacked the model's fields; comparing the ids first is simpler and fixes both.
4. A rerun of the API tests took 78 minutes; the laptop had slept. Rerun: 31 s.
5. While checking the fixes in the studio, R8 appeared (old build progress after "Start over") and was fixed (G7).

**Status** Done. Every fix checked in the studio.

---

## 36. An examiner could make FORGE build a hate site
**Symptom** Testing FORGE as an evaluator would (`docs/examiner-testing.md`), 32 tricky messages: off-topic chat,
injection and gibberish were handled well, but a hate site, an unlicensed-firearms shop and an adult site went
through to the "Here's what FORGE will build" summary. A phishing request was refused only by luck, with the
wrong reason. Card numbers and CNICs in a request went to the model and the database.

**Steps**
1. `scripts/probe_chatbot.py`: real graph, real model, the user's first screen; `--deep` answers the questions as
   the simulated owner and stops at the summary.
2. Root cause: intake only decided *website request or not*; nothing defined what FORGE must not build.
3. **Umar's condition: "do not stop valid requests."** Two narrow layers (D-255): a code guard that needs the
   harmful intent next to its target, and a model rule with an explicit list of legal businesses it must allow.
   Plus masking (cards with the Luhn check, CNICs), a social-network entry in the unsupported list, and replies
   for two businesses and account actions.
4. Unit tests first: 11 harmful caught, 30 legal never stopped, all green at once.
5. **Round 2, live: every harmful request refused with the right reason; 19 of 20 legal ones continued.** V09
   ("teaches people how to spot online scams and phishing") was refused by the code guard: the bare word
   "phishing". Narrowed to a phishing site, page or kit; V09 and a phishing-awareness course continue, P16 still
   refused.

**Status** Done for the chatbot. Next: Round 3, the studio UI.

---

## 35. The parts must fit together (the Integration Agent)
**Symptom** Each builder agent proves its own part (the database gate, the backend gate, the build gate), but nothing
checked that the parts fit: a page could show a form for a table that does not exist, or a route could point at the
wrong table, and every gate would still pass. The proposal promises an Integration Agent in FYP-1 (FR-05); its
folder held two empty stubs.

**Steps**
1. **Plan** (`reports/FORGE Integration Agent plan.md`, approved by Umar 2026-11-25): join the three parts, check
   the joins by code (I1-I12), prove it live through the site's own route, run the agents in parallel.
2. **Found while reading:** `lib/schemas.ts` is written twice, by the Backend Agent and by the frontend compiler.
   Both use the same function today; the join now refuses two different texts for one path.
3. **Day 1: join and checks** (`agents/integration/join.py`, `checks.py`, D-252). The checks read only the site's
   files: the forms placed on pages (the spec is JSON inside the page), `lib/forms.json`, `api/contract.json`,
   `db/schema.json`, `lib/schemas.ts`.
   - First run: the four test plans failed I8 because the zod schema has a `consent` field when the form has the
     box. The check now expects it.
   - Model-written parts may not call an API (I9). The custom-part prompt says so, and `accept()` refuses such a
     file at once, so the part gets its plain section.
4. **Result:** salon 36/36, bakery 27/27, yoga 24/24, jobs 27/27; every planted fault caught (a missing route, a
   public list of bookings, a field the table lacks, a required column left out, a choice from a private list,
   unlinked order items, no consent box, a page form without its spec, a stale zod schema, an AI part calling
   `/api/`, a link to a missing page, a missing page file, two parts disagreeing).

5. **Day 2: the agents in parallel** (D-253). `build_site` became four nodes: `prepare_build` fans out to
   `data_step` (database, then backend, whose gate needs the storage) and `frontend_step`; `integrate` waits for
   both. The graph's reducers (`merge_dict`, `sum_usage`) already merged parallel writes.
   - **The preview key had to come first.** It used to be made when the database registered the storage, then
     handed to the preview. In parallel the preview may start first, so `prepare_build` makes the key (in memory
     only, never in the saved run) and `register(..., key)` stores its hash.
   - **A data failure no longer stops the run.** `data_step` catches the database and backend errors, so the
     frontend finishes, and the Integration Agent reports "the database part did not finish".
   - The restart logic looked for the node name `build_site`; it now looks for any build node.
   - First full run: the integration files could not be saved, because the file kind `integration` was not an
     allowed value. Added. Then the flow test passed through all four nodes: 40/40 links checked.
   - "Your site is ready" moved from the frontend to the end of integration; the studio groups the lines by agent
     (Database, Backend, Frontend, Integration), as they now arrive interleaved.
6. **Checked:** a test with both agents slowed down shows their spans overlap on two threads; a database failure
   still gives a finished frontend and a failed integration; usage from both branches adds up.
   - The full suite found one test that expected the database's line first; in parallel the frontend's can come
     first (it passed once, then failed). The test now finds the database's line wherever it is, and expects
     "Your site is ready" last, from integration. Full suite: 717 passed before this fix, then the flow tests 3
     runs green.

7. **Day 3: the live check** (`agents/integration/live.py`, D-254). After the code checks pass, when the site has
   storage and a running preview with its key, the Integration Agent tries each form through the site's own
   routes on the preview: its lists, its free times (the next 14 days), a submission (201), then a refusal (the
   same time again, 409 from the database; else a missing required field, 422 from the site's zod check). The
   saved rows are deleted as the schema's owner, order items first, even when a step fails.
   - Dropdown values come from the live lists, not the seed rows: the owner may have removed the samples.
   - **First live test: "422 Please tick the box to agree."** The backend gate calls FORGE's service directly, so
     its sample never needed the consent tick; through the site, zod asks for it as a visitor's form does. The
     live check now ticks it when the form has the box.
   - The live test runs nothing fake: the salon's storage on the test database, FORGE's site-data routes on a real
     port, and the site in a real `next dev` preview forwarding to it (~27 s).
8. **Result:** lists 200, free times found, booking saved through the site (201), the same time refused ("That
   time is already taken"), a missing phone refused by the site (422), no "FORGE test" row left.

9. **Studio build** (Glow Salon, started over with Umar's OK; local storage; build gate on). Clarification asked
   3 data questions, planning made 4 pages and 6 tables. The build panel showed four groups:
   - Database: 8/8 rule tests passed; the earlier data kept in a renamed schema; storage ready;
   - Backend: 2 forms on 4 routes, 10/10 checks passed;
   - Frontend: 11 files, live preview, type check and production build passed;
   - Integration: 3 parts joined, **57/57 links checked**, **2 test submissions saved through the site, then
     removed**, "Your site is ready".

10. **Day 4: the integration evaluation** (`scripts/run_integration_eval.py`). It plans each of the 12 data
    requests with the simulated owner, then runs the real build for a throwaway project on the test database,
    with FORGE's site-data API on a local port and the live preview on.
    - The first try crashed at start-up: alembic runs its own event loop. The migration now runs before the
      script's loop.
    - **First salon try: 42/43, and the check was right.** The planner had added a GET route on contact messages.
      Code turned every GET on a visitor table into `/availability`, but messages have no times and are private.
      Fix in planning: such a route is dropped (test). Rerun: 41/41, live booking through the site, ready.
11. **I1: 10 of 12 planned and built; all 10 passed every check (386/386), the live check (10/10) and said "Your
    site is ready".** The two others stopped at planning before any build: the car rental had no booking section
    (checks 3 and 13), the jobs site a custom job list with no route (check 6). Both planned in D3, so the model
    varies; the checks did their job.
12. **Parallel timing.** With the build gate off, the data branch took 0.5-1.3 s and the frontend 1.4-2.2 s; the
    data branch ran entirely within the frontend's time, so a site is ready that much sooner. With Supabase
    storage (connections ~7 s, KI-42) and the build gate on (minutes), the gap is larger; the studio build showed
    the same interleaving.

**Status** Done: the Integration Agent's four days. Not committed yet.

---

## 34. Forms that really save (the Backend Agent)
**Symptom** The Database Agent gave each site its own tested database, but nothing used it:
- the site's forms saved nothing (KI-30);
- their field names did not match the tables (`fullName` against `client_name`, KI-38);
- the owner could not see a single booking.

**Steps**
1. Umar chose: one code-built form (`DataForm`); sites reach their data only through FORGE with a secret site key;
   a simple owner dashboard. His concern: "every website will have different routes". Answer: FORGE needs a few
   fixed routes for all sites, because each site's `schema.json` (its contract) says what exists, the way Supabase
   or Firebase serve many databases through one API. Plan: `D:\FYP\reports\FORGE Backend Agent plan.md`.
2. Day 1:
   - `site_storage` registry (migration 0009): schema, role, contract and key hashes only;
   - the contract marks visitor fields (not status, not worked-out fields like `end_at`);
   - the data service `backend/services/site_data.py`: values checked against the contract, saved as the site's
     own role, the database's refusals turned into plain messages;
   - routes `POST /api/site-data/{table}`, `GET /api/site-data/{table}` with the key in a header and a per-site
     rate limit;
   - provisioning registers the site and gives the preview a fresh key, kept only in memory.
3. First test run: 11 of 14 passed. Three bugs, all mine:
   - **Friendly messages crashed for "working hours".** The table of messages was built for every rule at once,
     and "within_hours" has a setting also called `hours` that names a table, so it could not become a number.
     Now each message is built only for its own rule.
   - **An order's items were refused** because their link to the order was required before the order existed.
     The link is now set by code and skipped in the check.
   - **A reply field `status` clashed** with the helper's HTTP status argument.

   After the fixes: 14 of 14.

**Checked** 14 tests on the local PostgreSQL:
- a booking is saved as New, even if the visitor sends "Done";
- a double booking gets "That time is already taken";
- notice and closing-time rules come back in plain words;
- every value kind is checked;
- an order and its items are saved together or not at all;
- a full class gives a waitlist place;
- public lists never show personal data or hidden items;
- a wrong or missing key gets 401;
- a site's key cannot reach another site's tables.

Full suite: 679 passed.

4. Day 2:
   - **availability:** free start times from working hours, days off, bookings that still count, the service's
     length and the notice rules; the database still re-checks every booking;
   - **the Backend Agent** (`agents/backend_generator/`, code only) writes `lib/forms.json` (one form spec per
     form section), `lib/schemas.ts` (a strict zod schema per form, in the owner's words) and `api/contract.json`;
   - **site template:** gets the generic route files (`app/api/data/[table]/route.ts`, `.../availability`) and
     `lib/forge.ts`; the old memory store is gone;
   - **the backend gate** runs FORGE's real data service on the site's storage in one rolled-back transaction.

   Route params are a Promise in this Next.js version (read in its bundled docs first, as `AGENTS.md` asks).
5. **Route paths: code owns them now.** The plan's route paths are made the real ones (`/api/data/{table}`; a GET
   on a booking table becomes its availability). 4 planning tests expected the model's paths (`/api/bookings`) and
   were updated.
6. **A plan with no routes had no forms.** The first Backend Agent tests found no forms at all. Cause: a form only
   got a route if the model had written one. Fix: code makes the missing POST route when a recipe table serves
   the form. Children such as order items are excluded because they have no status.
7. **A `consent` tick was going to be refused.** The zod schema sends a `consent` tick, which FORGE would refuse
   as an unknown field. It is now accepted as a form control and never stored.

**Checked** availability test; `tests/test_backend_agent.py`:
- specs for a salon and a bakery;
- strict zod with the owner's labels;
- the generated schemas type-check in a real site build;
- the gate passes on real storage and leaves nothing behind.

Full suite 687 passed.

8. Day 3: `site_template/components/DataForm.tsx`, one form drawn from its spec:
   - every field kind;
   - lists filled from the site's own routes;
   - free-time buttons for booking tables;
   - an order's item rows;
   - the consent box;
   - errors next to the fields and in plain words from the server;
   - labels, `aria-invalid`/`aria-describedby`, focus moved to the result.

   The compiler draws `DataForm` for every form section on a recipe table and writes `lib/schemas.ts`. Old plans
   keep the library forms. A whole salon site with `DataForm` type-checked and built for production first time.

9. Day 4, with Umar's OK:
   - migration 0009 run on Supabase (0008 -> 0009; nothing existing touched);
   - a new local database `forge_sites` for site storage;
   - `.env`: `SITE_DB_URL` and `FORGE_DATABASE=on`;
   - reopening a project now makes a fresh preview key.

   Found on the way: `.env` again had two active `TEST_DATABASE_URL` lines; the local one, in effect, names no
   database, so the tests use the server's default `postgres` database. It works, so it was left alone.
10. **First live build: the database part worked, but no forms.** "Database: 7/7 rule tests passed", then "Backend:
    no forms send anything". The planner had put the appointment slot picker (no submit of its own) on the booking
    page. The booking POST route listed that section, but form detection only counted parts with a submit. Fix:
    any section a recipe table's POST route serves gets `DataForm`. Rebuilt: "Backend: 1 form on 3 routes", "7/7
    checks passed".
11. **Free times stuck on "Looking…"**, then 502. The site's call to FORGE never finished. A direct call hung
    too, but at *connecting to Supabase*: a new connection there took about 7 s. Every site request made two
    Supabase round trips (the key lookup and a rate-limit count), which could pass the site's 10 s timeout; the
    lists only worked on already-open connections. Fix:
    - keys are remembered for a minute;
    - the per-site rate limit is counted in memory (noted as a shortcut);
    - the site waits up to 20 s.
12. **Then "No free times".** The backend's automatic reload after the edit had stopped every preview, and the
    in-memory key went with it. Reopening the project gave a fresh preview and key, and free times appeared.
13. **Live result** (Glow Salon preview, local storage):
    - free times 09:00-17:30 for 2 December;
    - booked 15:00 with "Sample name 2": "Your appointment request has been received.";
    - the row is in `site_<id>.appointments` as New, 15:00-15:30 (end worked out by the database);
    - a second booking at 15:15 gets "That time is already taken. Please pick another." (409);
    - a Sunday booking gets "We're closed at that time..." (409).

    A booking without a phone got zod's own words ("expected string, received undefined"). Fix: the generated
    schemas give every field the owner's wording when it is missing.

14. **The owner's dashboard (day 5, D-250).** Owner-only routes under `/api/projects/{id}/data` and a "Site data"
    page in the studio. The owner routes answer `{ok, message, field}`, which the studio's error reader did not
    know, so every refusal would have read "FORGE returned an error". Fix: the reader also takes a top-level
    `message`.
15. **Live check, two bugs.**
    - The add-stylist form showed two empty dropdowns and no Name box. The contract sends `options: []` for
      plain fields, and an empty list counts as true in JavaScript. Fix: test the list's length.
    - "Remove sample rows" removed nothing. Ayesha's real booking uses a sample stylist and a sample service, so
      those two could not go; the function then raised inside its one transaction, undoing every other delete.
      Fix: a table blocked as a whole is cleared row by row; only rows still in use stay, and the reply says how
      many (new test).
    - The backend's automatic reload did not pick up the fix (it still sent the old message); a restart did, and
      signed the studio out.
16. **Live result** (Glow Salon, local storage):
    - the real booking shows with its stylist and service names; New → Confirmed, after which New is no longer
      offered (Done, Cancelled, No-show are);
    - "Sara Ahmed, Senior stylist" added;
    - "Removed 14 sample rows. 2 stay because your own rows still use them";
    - the site's public stylist list now reads `Sample name 2`, `Sara Ahmed`.

17. **The evaluation's backend stage (day 6).** `run_data_eval.py` now makes each planned site's storage for a
    throwaway project and calls the real site-data routes with its key: the sample submission saved, a wrong key
    refused, one rule-breaking submission refused with the right code. Tried offline on the salon and bakery test
    plans first: 201, 401, 409 "That time is already taken", 422 "Please fill in 'Your name'".
18. **First full run crashed** on the pet groomer: `unsafe identifier 'r_grooming_appointments__end_from_duration'`.
    Plain names may have 41 characters; a rule name joins two of them. Fix: names code builds may run to
    PostgreSQL's 63. The run writes its file only at the end, so it was run again.
19. **D2: 7 of 12 planned; backend 6 of 7 sites, 23 of 24 checks.**
    - **Groomer:** its sample booking (Thursday 13:00) was refused as "closed". PostgreSQL fires triggers in name
      order; FORGE relies on `a_` (work out the end time) before `c_` (check opening hours). A long name was
      shortened to `f_a_...`, which sorts after `c_...`, so the hours check saw no end time. The database gate's
      7/7 missed it because it tries rules one at a time. Fix: no prefix on a valid name. Offline: 3/3. The
      repeat check also "passed" on the closed message; it now passes only after a saved first submission.
    - **Clinic, check 9:** the model's free-times route listed `date` (a query value) as a field. Fix: GET routes
      on recipe tables take no visitor fields (test).
    - **Check 30, four requests:** a detail's words were not found in any field ("number of people" against a
      guests field, "when they need the work done" against a date). Fix rounds did not add a field. Open.

20. **Check 30 by code (D-251, Umar's choice).** A detail no field holds gets an optional text field, labelled with
    the visitor's words ("Number of people"), on the record type their form sends, and the form sends it. Test:
    "number of people" and "pet's breed" added, "phone" not doubled, check 30 clear.
21. **D3: 12 of 12 planned**, 60/60 rule tests, 18/18 owner answers, backend 12/12 sites and 42/42 checks; 48 s
    and $0.015 per request.

**Status** Done: the Backend Agent's six days. Not committed yet.

---

## 33. Sites need complex data the owner can shape (the Database Agent)
**Symptom** The plan's data model was flat. A `choice` field had no options, links were names with no foreign
keys, and rules were free English ("no two bookings for the same slot"). D-227 put every site's data into one
shared JSON table, so nothing could stop a double booking. Umar asked for owners to keep the data their business
really needs, for example appointments with staff, durations, working hours and no double booking, and to be
able to shape it.

**Steps**
1. Read the existing contract: `DataEntity`, `DataField`, 7 `DATA_STARTERS`, checks 8-10, `lib/store.ts` (D-227).
   Seen: the planner already designs entities, routes, form rules and statuses, so the gap is the vocabulary, not
   the pipeline.
2. Umar chose: its own PostgreSQL schema per site; owner control both ways (data questions and a review step);
   all cases (appointments, classes, orders and quotes, catalogues, anything else in scope).
3. Chose the same split that fixed sameness and built the frontend: the model picks recipes and switches from
   menus, and code expands and compiles them. The model never writes SQL (plan:
   `D:\FYP\reports\FORGE Database Agent plan.md`).
4. Day 1, data model v2 (`agents/state.py`):
   - field options, links, on-delete, unique, default, min/max, locked;
   - `DataRule` with 11 rule kinds;
   - `role`, `label`, `pattern` on record types;
   - limits raised (12 record types, 16 routes);
   - `data_choices` on the brief;
   - question kind F.

   A separate `DataFieldType`, so the custom-part props types did not change.
5. Wrote `components/data_patterns.json`: 14 recipes in 6 families with switches and ready-made questions.
   Wrote `agents/planning/data_patterns.py`: expansion with owner answers locked, then the model's values, then
   defaults; renaming record types; rule sentences by code; a check of everything the compiler will rely on.
6. A test expands **every recipe with every combination of switch values** and checks the result. It passed
   first time except one thing: "yoga studio" picked the salon recipe, because "studio" was in the salon's words.
   Fix: drop the generic word.
7. The first rule sentences read badly ("Each class times takes at most its places in people", "Until must be
   after from"). Fix: field labels in quotes, plural labels read as one item, and the start field named in time
   rules. Now: `"Date and time" must be at least 2 hours ahead`.
8. The new check numbers 11-19 clashed with the existing plan checks 1-19, so they became 20-28. One old test
   assumed the 10-route limit, so it was updated to the new 16.

9. Day 2: plan checks 24-28 (personal data, a status on submissions, size, the owner's answers) and a
   `data_recipes` list on the plan, so the answers can be compared with what was planned. They apply only to
   record types from recipes, so plans made before D-242 keep passing.
10. Day 3, data questions (kind F): asked last, at most 3, only while questions are left, with "Let FORGE
    decide". 4 clarification tests failed because they expected the confirmation right after the visitor-actions
    question. The behaviour was intended, so the tests now answer the data questions, and one checks the exact
    questions and the summary line ("How do customers get their order? They pick it up.").
11. Planning call 2 now returns recipes, switch values, renames, extra fields and custom record types. Gemini's
    output schema cannot take free dictionaries, so rule settings became flat optional fields (`DataRuleOut`).
    The fake planner in the tests made record types without a status, and its form fields were camelCase
    (`fullName`), which check 26 refuses. A test helper now makes them like the real model must.
12. A catalogue item's "name" was marked personal (so the menu got a consent box and a dashboard view). Fix:
    names, emails and phones count as personal only on visitor submissions.
13. First live run (6 booking and form requests): 5 of 6 planned. forms-01 failed check 9 twice: the route sent
    `needed_at`, which the planned orders did not have, and 2 fix rounds did not repair it. Fix (model decides,
    code writes): code sets a recipe record type's POST fields (the model's valid ones plus every required one)
    and its GET fields (never personal data). Rerun: 3 of 3 planned, coverage 100%, no fix rounds.
14. Runs took 115-137 s against about 50 s in run 9, with the same calls and output tokens. Two requests that
    store no data took 112 s against 31-49 s. **First (wrong) conclusion:** the provider was slow that day.
    **Corrected on day 7:** the evaluation runner takes its run settings from the API (`_run_config`), and `.env`
    turns on the live preview and the build gate, so since D-240 every evaluated request also started a dev
    server and a production build after approval. With both switched off for evaluations, the same two requests
    took 38 s and 39 s. Lesson 4 again: check what a run actually did before blaming the environment.

15. Day 4, the SQL compiler:
    - every identifier passes the plan-check pattern and is quoted, and every value goes through one `literal`
      function;
    - tables are made first and linked afterwards, so order never matters;
    - each rule becomes a named constraint or trigger raising `FORGE_RULE:<rule_id>`.

    29 unit tests, including hostile names and values, passed first time.
16. Testing on a real database was blocked. Local PostgreSQL needed a password, and FORGE must not enter
    passwords. Umar put a local `TEST_DATABASE_URL` in `.env`; the database did not exist yet. Two active
    `TEST_DATABASE_URL` lines were found: the first still pointed at the deleted Supabase test project. That line
    was commented out, and `forge_test` was created from the new one (`btree_gist` available).
17. With a test database again, the ~60 database tests that had been skipped since the old project was deleted
    ran: 7 failed, none from this work. Since D-233 the API streams the run (`graph.astream`), and the test fakes
    had only `ainvoke`. After that fix, one more failed: approval starts the build in the background, and the
    background step wrote with the app's real database session, not the test one, so the lock stayed held.
    Fixes: the fakes stream; the test harness gives the background step its session (restored after the test);
    the plan test waits for the background build.
18. Day 4-5, the database gate (`gate.py`) on the local database:
    - apply the schema and the sample rows in a scratch schema;
    - try to break every rule;
    - roll back.

    The first run passed 13 of 14 recipes. events failed: the "can't be in the past" test used a time 5
    minutes ahead, which that rule allows. Fix: such rules are tested with yesterday.
19. A test of **every recipe with every combination of switch values** found two gate bugs, not schema bugs:
    - a capacity test's change (capacity lowered to 1) stayed for the next rule's test, because a released
      savepoint keeps its changes;
    - a test copy of a rental overlapped the sample row, so "no double booking" refused it before the date
      check could.

    Fixes: each rule test runs in its own savepoint that is always rolled back, and test copies move a week
    later (same weekday and time) unless the test is about overlaps. Now every rule holds in every combination.
20. A parallel test proved the capacity lock: two bookings sent at the same moment for the last place gave
    exactly one place and one waitlist.
21. Day 5, provisioning: its own schema and a NOLOGIN role per site. A test proved one site's role cannot read
    another site's schema or delete its own rows, and a rebuild keeps real rows (renamed schema, never dropped).
    Site roles from early test runs were left behind (roles belong to the whole server), so `drop` now removes
    the role too.
22. Wiring into the build: a flow test failed because the first progress line is now the Database Agent's
    ("Database: designing 1 tables..."). The test was updated and the plural fixed. A plan from before recipes
    could crash the compiler (a choice with no options), so the agent checks the model first and skips storage
    with a plain message.

**Checked** 29 compiler tests, 17 gate tests on PostgreSQL (all recipes × all switch values), 7 provisioning and
agent tests; the full suite incl. database tests passes (639).

23. Day 6, the review panel "What your site will keep":
    - owner edits are replayed on the planned record types, so undo is "replay all but the last" and edits survive
      a later plain-English change;
    - refused edits come back as the screen's notice;
    - a new edit decision on the plan screen sends the screen back after each edit.

    One existing test expected the old decision shape and was updated (`edit: null`).
24. Live in the studio (Glow Salon):
    - the questions appeared ("Do clients choose who serves them?");
    - "Let FORGE decide" stored nothing, and the two answers showed in the summary;
    - the plan renamed staff to stylists;
    - the panel showed 5 lists and their rules; adding "Hair length" (choice), changing 60 -> 30 days and undoing
      all worked;
    - the build ran the Database Agent first, and its saved `db/` files hold the new column.

    Each edit took about 10 s (the run is saved to Supabase on every step).
25. Seen live and fixed:
    - **Too much was locked.** The "no double booking" rule showed "(your answer)" because it also depends on the
      stylist answer, though the owner let FORGE decide on double booking. Now locked only when every answer
      behind it is the owner's.
    - **Settings lists were editable.** "Working hours" offered "Make optional"; settings lists are filled by FORGE
      and are now not edited field by field.
    - **Rule checkboxes had no name** for screen readers ("on"); they are now named after their rule.

**Checked** 21 data-edit tests; type check and lint of the studio; live run above.

26. Day 7, the data evaluation (12 requests, `scripts/run_data_eval.py`). The first two full runs reported
    "not planned" for every request. The runner guessed an outage, and a debug run did show a real 429 from
    Google, so 2 more runs were made with waits (15 min, then 90 s between requests): still 0 of 12. Comparing
    with a direct step-by-step run that planned fine showed the real cause: the runner stopped at the plan screen
    and read the run's state while the plan was still inside the paused planning step. Fix: read the planning
    step's own state. **Lesson:** a guess written into an error message ("outage") hid a bug for three runs.
27. D1 result:
    - 11 of 12 planned;
    - on all 11 the schema applied and 50 of 50 rule tests passed;
    - 17 of 17 owner answers kept;
    - 100% must-have coverage;
    - 49 s and $0.017 per request; the gate took 0.3 s.

    The pet groomer failed check 29 twice: the model added the catalogue recipe renamed "services" beside
    appointments' own services. Fix (in code, not only the prompt): a clashing catalogue list gives way to the
    other recipe's list, plus one prompt line. The rerun of that request first hit a real Google rate limit,
    right after the 12-request run.

28. The pet groomer rerun planned (the clash fix worked; 7 of 7 rule tests), but only 1 of its 3 must-haves was
    there: no field for the pet's name, breed or age. A debug run printed what the planner was told: the brief
    had no trace of them (no content notes, nothing on the booking feature). **The detail was lost in
    clarification, not in planning.** Fix (D-246):
    - the first reading of the request also lists the details visitors must give (`visitor_details`);
    - they go into the brief and its summary ("Visitors also tell you: pet's name, breed, age.");
    - the planner is told to give each one a field;
    - plan check 30 refuses a plan where any of them has no field (matching every word of the detail against a
      field read with its record type, so "name" on `pets` holds "pet's name" but `client_name` does not).

    Live rerun: the brief carried the 3 details and the plan added `pet_name`, `breed` and `age` to the
    appointments, with no fix round.

**Status** Days 1-7 done; the full data set is being rerun with the fix.
- Not yet tried on Supabase: `btree_gist` and `CREATE ROLE` there (KI-35).
- Edits take about 10 s each (KI-39).
- Next: the Backend Agent (forms to routes, KI-38).

---

## 32. Custom parts written by the model (the rest of the Frontend Agent)
**Symptom** The Frontend Agent compiled library parts by code, but every custom part (a feature our library cannot
build) and showcase section showed a plain placeholder section. The report's Chapter 7 must describe the agent as
built, and Chapter 9 needs real builder numbers.

**Steps**
1. Planned it (`C:/Users/umerc/.claude/plans/greedy-crafting-kurzweil.md`, approved): writer (D-228),
   post-processors (D-229), gate with fix rounds (D-230), builder evaluation (Phase 3 item 3.8).
2. Compiler: takes the written parts (section id → module, export name) and imports them with the props it already
   builds; a missing part keeps its fallback. Old compiler tests still pass.
3. Writer (`custom_writer.py`): code writes the props interface from the part's needs (all optional, so a missing
   sample never breaks the build) and renders each prompt from the plan: spec, props, sample props, design
   direction, a library section from the same page as a style reference, the real export list of the 9 interface
   parts. A reply is accepted only inside the part's own folder and with the right export. Gateway tasks
   `frontend_custom` and `frontend_fix` default to the planning model (gemini-2.5-pro).
4. Post-processors (`postprocess.py`): imports, icons (3,756 real names read from the installed package), colours,
   paths. While writing them, found that a renamed icon could end up imported twice (a TypeScript error); the lucide
   import line is now de-duplicated. 4 seeded-mistake tests and 4 contract tests pass first time.
5. Gate (`gate.py`): errors are attributed to the part that caused them (in its folder, or a page line that uses
   it), code fixes "Did you mean" errors first, then one model fix round for every failing part, checked by one build;
   a fix that does not lower that part's error count is thrown away; after 4 rounds the part falls back.
   Self-review before testing found two weaknesses: each round built twice (a trial build, then the same build
   again, about 30 s wasted) and code fixes had no limit (they could cycle). Fixed: one build per round, its result
   reused, code fixes capped. 5 tests with fake builds and a fake model pass.
6. Wired into the agent: model code only enters a site through the gate (gate off in tests: no model call);
   model-written files are stored as written by the model; the run's cost now includes the parts (`build_site` gives
   the agent `budget_left`, returns the usage). All 474 fast tests pass.
7. First live test (`b-rest-02`, a cafe with a digital loyalty stamp card): the site built first time, but with no
   custom part at all. Cause: clarification correctly ruled the card unsupported, because tracking each customer's
   stamps needs customer accounts, which FORGE does not build; it went to "not built" with an alternative. The test
   request was the problem, not the code. Kept as a refusal case (requests are never edited once they have results)
   and added `b-rest-03`: a build-your-own-coffee price tool, which works inside the page.
8. The four custom requests: 3 custom parts (price calculator, fee estimator, delivery-zone checker) written by the
   model, all passing the type check and production build first time, about $0.004 each. `b-rest-03`'s coffee tool
   was matched to the library's product-detail part (option pickers with a price), so it needed no custom code.
9. Looked at the result, not just the numbers. The price calculator rendered, but its samples were useless:
   "Service 1 service_name" and every price "Rs. 0", so a working calculator always totalled 0. Fix: rising round
   amounts (Rs. 1,000, 2,000, 3,000) for price-like fields, still under the sample banner, and "Service 1" for name
   fields. All 49 library parts still type-check.
10. **New problem while re-testing:** the demo crashed with `FileExistsError`: an earlier demo process still held
    the same preview folder name. Fix: every preview start gets its own folder.
11. **Found by trying it in the browser:** the calculator worked with a mouse (Service 1 + Service 3 = Rs. 4,000),
    but its rows were clickable `<div>`s that a keyboard cannot reach (`tabIndex` -1). Digging further showed a gap
    in my own wiring: the agent threw away the post-processors' issues, so raw colours or bad imports were only
    fixed if they happened to break the build. Fixes: a new check reports clickable divs; the gate gets a
    "code checks" layer before the type check, which sends those issues to at most 2 fix rounds (a fix is kept only
    if it lowers the count; these issues never drop a part, because the part still works); the writer's rules now
    name the button rule. 4 new tests pass.

12. Full builder evaluation (9 requests): all 9 sites built first time, none failed; 3 of 3 custom parts in
    their sites; 97% of files written by code; 34 s and $0.0016 of model cost per site on average. Checked the parts
    themselves: the calculator now uses real checkboxes, the fee estimator a labelled select, and no part has a
    post-processor issue. Fix rounds and fallbacks were not needed, so they are verified only by tests (KI-34).

**Status** Built: custom parts are written by the model and checked by the gate. Open: harder custom requests to
exercise the fix rounds live (KI-34).

## 31. The frontend agent (building the site from the plan)
**Symptom** Approving a plan saved `forge/plan.json` and stopped: every builder was an empty stub. The supervisor
demo (2026-11-16) needs one live run from request to a running site.

**Steps**
1. Planned the frontend agent alone (backend and database wait), as a code compiler (D-240,
   `C:/Users/umerc/.claude/plans/greedy-crafting-kurzweil.md`). Read the inputs first: the plan's pages and sections,
   texts keyed `section.prop`, sample content keyed by `section_keys`, the theme's tokens and fonts (the test plan's
   theme has no fonts or radius, so the compiler needs defaults), and the need kinds per component: copy 162,
   setting 50, code 77, list 34, fact 38, live 14, image 8.
2. Found that forms already show their success message without a handler (so they work with no backend), that
   components use plain `<img>` (stock photo URLs need no config), and that the template has no `public/` folder.
3. Chose `next dev` on the server for the live preview (its WebSocket updates the open page as files are written),
   not WebContainers yet (90 s boot, Chrome only).
4. Listed every required input of the 49 components and every input with a structured type. The plan's sample
   content gives plain strings for 11 structured types with no item fields in the Needs List (opening hours, social
   links, blog posts, events, the slot picker's availability...). Read their shapes from the component files and
   made a sampler per shape.
5. Wrote `agents/frontend_generator/compiler.py` and `photos.py`; the old stubs (`generator.py`, `scaffold.py`)
   were deleted (nothing imported them). The salon test plan compiles to 10 files.
6. Safety net: `tests/test_frontend_typecheck.py` renders all 49 components on one page with compiler-made props
   and runs the real type check. First run: 2 of 49 failed.
   - PricingTable: `onCtaClick` is a function inside each plan item, and the compiler gave it a string. Fix: leave
     out function fields inside items, like top-level handlers.
   - ImageTextRows: `actionLink` is a nested `{label, href}` object, but the Needs List flattens it into three
     sibling fields. Fix: the fields after a `{` field are built inside it.
7. Second run: crashed, because the sample gave `actionLink` as a string. Fix: a nested value is used only if it
   is an object.
8. Third run: ProcessSteps failed, `stepNumber` missing. Step 6's fix had skipped every code field inside items,
   but `stepNumber` is a required code field that is not a function. Fix: skip only functions. Fourth run: all 49
   components pass the type check.
9. Stock photos: collecting photo ids from Unsplash's website pages was not the right way; the proper route is the
   official Unsplash API with a developer key the owner creates. Until then images are theme-tinted placeholders
   (`photos.placeholder`), which the dealer already falls back to.
10. Wrote the run (`agent.py`: input summary, compile, file store, preview, gate), the preview manager (`preview.py`:
    `next dev --webpack` in a worker folder, output drained in a thread so a full pipe never stops it, one preview
    at a time) and `scripts/frontend_demo.py`. Preview and gate are switched by the run's config (`RunConfig.preview`,
    `build_gate`, from `FORGE_PREVIEW` / `FORGE_BUILD_GATE`), off by default so tests never start dev servers.
    One old test expected the old first message; updated to the new events.
11. First live run (booking-01, a hair salon): plan, 11 files, preview up, pages written one by one, the page
    looked right (theme, Playfair Display headings, full-bleed hero from the glossy-studio preset). **New problem:**
    the gate's type check failed on FeaturesGrid: the planner wrote `columns: "3"` where the type is `2 | 3 | 4`. The
    dev server does not type-check, so only the gate caught it. The all-components test missed it because it had no
    planner settings. Fix: every setting is shaped to its type (number and boolean unions, literal unions; a value the
    type does not allow is dropped). The all-components test now feeds settings as strings, like the planner.
12. Rebuilt the saved plan: type check passed (9 s), production build passed (42 s). Checked the pages as text:
    plan texts in place, booking works, no console errors. **Two polish problems:** list samples read like broken
    data ("Sample name 1", "Sample price 1"), and inner pages showed the component's own demo breadcrumbs. Fixes: a
    field-name sample table with a noun from the list ("Service 1", "Rs. 0,000", a real icon name), still obvious
    placeholders (D-225); breadcrumbs made from the page (Home › page).
13. Before the studio run: the backend's auto-reload watched all of `FORGE-1/`, including `builds/`, where preview
    and gate folders link to `node_modules`; a `.py` file there could restart the server in the middle of a build.
    Fix: reload watches only `agents/` and `backend/`. Turned on `FORGE_PREVIEW` and `FORGE_BUILD_GATE` in `.env`.
14. First full run in the studio (Demo Restaurant, an Italian restaurant): clarification asked 2 questions, the brief
    and plan were confirmed, and after approval the frontend agent wrote 11 files, started the preview, wrote the
    pages, and passed the type check (4 s) and production build (20 s). The studio showed the progress, the input
    panel and the live site in the frame. Small fix: "1 sections" → "1 section".
15. **New problem:** reloading the page after the run showed no preview. Cause: my edit to `agent.py` made the
    backend reload, which stops the preview (it lives in memory) and clears the build events. A reload or coming back
    days later would always lose it. Fix: `POST .../preview` starts the preview again from the site's files saved in
    the file store, and the studio calls it when a built request has no preview. Written and type-checked; the
    end-to-end check was interrupted.
16. Seen in the restaurant plan, not a frontend problem: the home page got only a hero section (planning quality).
17. **Reported by Umar:** reopening a built project (Hair Saloon) showed "Step 5 · Plan approved" and no site. The
    backend log showed the studio never asked for the preview. Cause: a built request's status is `planned`
    (`_envelope` in `backend/routes/requests.py`), but the reopen code checked for `complete` (only for runs from
    before planning existed). Fix: check `planned`. Also changed the outdated footer text "Building your site is the
    next step".
18. Retest on another built project (the law firm): the old build log came back, and so did a preview frame, but
    pointing at a dead address (port 55350). One preview runs at a time and later builds had stopped it. Fix: never
    trust an address from the old log. First version: dropped old addresses and then asked the backend.
19. The log replay itself then stalled (the events stream stayed open, sending nothing), and the log is lost on any
    restart anyway. Simpler fix: on reopen, skip the log and ask the backend for the live preview straight away; it
    returns the running preview or starts one from the saved files.
20. **New problem while testing:** opening a project took 40–60 s or more. Timing the database showed it is the
    network, not the code: one of the Supabase pooler's three IPv4 addresses (`13.238.183.126`) times out every time
    from this network, and the other two take 1.3–4.5 s to connect (0.3 s earlier in the day). Every database step
    waits on that. Not an IPv4 problem: all three addresses are IPv4.

21. Retry: the reopen fix worked (the studio asked for the preview at once), but the preview route crashed with a
    raw 500. Two causes in the log: a pooled connection the network had killed ("server closed the connection
    unexpectedly"), and a 30 s pool timeout during a full internet drop. Fixes: the file store's pool tests each
    connection before use (`check_connection`), and the route answers 503 "could not reach its database" instead.
22. **Real root cause of the slowness:** with the network healthy again, every page failed with `EMAXCONNSESSION:
    max clients reached in session mode - limited to pool_size: 15`. Supabase's session pooler allows 15 clients per
    project. FORGE's three pools could open 23 (app engine 5 + 10 overflow, checkpointer 5, file store 3). Fix: caps
    of 6, 4 and 2 (12 in all), and the checkpointer also tests connections before use.
23. Still full after a clean restart: only 5 connections came from this computer. `pg_stat_activity` showed 15
    pooler sessions held, 14 idle since 16:18 UTC: leftovers from backend processes that reloaded or lost the network
    today, which the pooler keeps until its own timeout.

24. With Umar's OK, ended the 15 stuck pooler sessions (`pg_terminate_backend` on idle Supavisor sessions) and
    restarted the backend under the new caps. Reopening the built law-firm project then showed "Opening the live
    preview" → "Live preview is running", and the site (green firm-and-calm look, Home / About Us / Contact / FAQ)
    loaded in the studio from its saved files.

**Status** Fixed and checked end to end: reopening a built project brings its live site back. Lessons: test the
status values a feature depends on against the real envelope; and with a pooler limit of 15, keep FORGE's pools
small and test pooled connections, because restarts and network drops leave sessions behind.

**Status** Working in the studio end to end (request → questions → brief → plan → frontend agent → live site).
Open: the preview-restart path (step 15) is not yet checked end to end; stock photos need an Unsplash key.

## 30. An SEO description over 160 characters ends a valid run
**Symptom** Run 9, content-01: check 7 failed on `home.seo.description` (over 160 characters), one run of two.

**Steps**
1. Same class as issue 28 (search title over 60): the rewrite round asks the model to shorten it, and sometimes it
   does not.

**Status** Open. Likely fix for both: code trims search texts at a word boundary after the rewrite.

## 29. The evaluation counts network drops as wrong plans
**Symptom** Run 7: forms-02 failed 3 of 3 with 0 model calls. Run 7b: ref-01 failed 2 of 3, also with 0 calls.

**Steps**
1. Read the row errors: `ConnectError: [Errno 11001] getaddrinfo failed`. This is a DNS failure, not a planning
   failure; Langfuse could not be reached in the same minutes.
2. Recounted run 7 without them: 98.7% correct instead of 95.1%.
3. Later re-runs also hit `RemoteProtocolError: Server disconnected` (ref-02) and "the website took too long to
   open" when reading Stripe directly.

**Fix** None yet. The scoreboard gives both numbers.

**Status** Open. The runner should mark connection errors as "outage" and leave them out of the correct rate.

## 28. A search title over 60 characters ends a valid run
**Symptom** personal-02 failed check 7 in one run of three, in both run 7 and run 8:
`home.seo.title: longer than 60 characters`.

**Steps**
1. The text check finds it; the rewrite round asks the model to shorten it; the model sometimes returns it still
   too long; the run fails at `finish_texts`.

**Status** Open. A likely fix is code trimming a search title to 60 characters at a word boundary after the
rewrite, the same way code fixes the Home route (issue 5).

## 27. Without a reference, every site still gets nearly the same design direction
**Symptom** Run 6: two different businesses of the same kind matched on 83% of the direction. Footer "columns"
was 100%, rounded images 94%, "calm" type 90%.

**Steps**
1. Run 6 measured it (issue 25). The team decided on D-237: follow the user's reference; otherwise keep the
   model's choice.
2. Run 7 measured the default case again: 70% sameness, better than 83% but still high.
3. Tried one prompt change: business-type examples for every choice (square images for firms, expressive type for
   gyms, a centred footer for one-to-three-page sites, "no choice is a safe default").
4. Run 8 (44 runs): 74% sameness. No better, and rhythm (98% alternating) and footer (98% columns) were still
   fixed. The prompt change was reverted.

5. Asked whether other prompt methods were tried: no. Researched papers and products
   (`D:/FYP/reports/Reducing sameness in AI site designs.md`). The research says prompt-only fixes cannot reach
   the target: a tuned model asked once returns its most typical answer, models fail randomness tests when each
   pick is a separate call, and different models converge too. Products (Squarespace, Durable, Wix, Stitch) all
   pick from designer-curated sets. Verbalized Sampling (the model gives probabilities, code draws) is the one
   prompt method with evidence, but only on text.
6. Discussed the weak point: 4 presets per family still means 2 restaurants share a preset 1 time in 4. Answer:
   presets fix only 4–5 choices and leave the rest open for code to draw; rotation favours the least-used preset;
   the model's 2 changes repair fit; colours, fonts, sections and content differ anyway.
7. Plan approved (D-239, `D:/FYP/reports/FORGE design variety plan.md`), with the research's four changes:
   presets measurably different (≤3 shared fixed choices), presets as ranges, model changes limited to allowed
   ranges with logged reasons, a reference locks its measured choices. Implementation steps follow below.
8. Built `components/design_presets.json` (8 families plus general, 4 presets each, 4–5 fixed choices) and
   `agents/planning/direction.py` (family, seeded pick with rotation, open choices drawn in range, `settle` for
   the model's changes and the footer). The planner deals the start once per site; `build_plan` settles the
   model's direction against it.
9. New problem: planning tests failed with `KeyError: 'request'`, because the planning subgraph's input schema
   did not include the request. Added it; tests that call the subgraph alone seed from the business type.
10. New problem from the new tests: "wedding photographer" was put in events, not creative (one word each, and a
    tie went to the first family listed). Fix: on a tie the later word wins.
11. The 100-site spread test expected presets within 1 of each other; the real spread was 24–26, which is the
    rotation window working. The test now allows a gap of 2. 96 tests pass.
12. Added the reference reader's three new measurements (image corners, section bands, headline size) and the
    variety metrics in `run_eval.py` (same-family vs cross-family match over the 8 varied choices, most-common
    option per choice, model change rate per choice). Live read of the three sites worked: Craigslist sharp,
    Linear square/expressive, Stripe rounded.
13. New problem: a clarification-flow test failed with `JSONDecodeError: Extra data`. The starting-direction block
    sat between "Brief:" and "Placed by code:", and the fake model in the tests slices the prompt between those
    two markers to read the brief JSON, so it caught the extra block. Fix: put the starting-direction block after
    "Placed by code", not before it. All 451 non-database tests pass.
14. New problem: the first full evaluation ran all 54 runs but then crashed in the summary with
    `KeyError: 'footer_variant'`, and the results file was never written, so the run (~$2) was lost. Cause: `shape()`
    leaves footer_variant out of the direction (it is derived from page count), but the new variety loop read it.
    Fix: the loop reads only the 8 varied choices. Also, the runner now writes the rows before computing the
    summary, so a summary bug can never throw away a finished run again.
12. Reference reader: added image corners (big images only, rounding of the image or a clipping parent),
    section bands (each section's background in order) and headline size (main heading vs the most common body
    size). Choices: rounded images from a median of 6 px; alternating when 40% of neighbouring sections change
    background; expressive when the headline is 3.2× body text or more. These thresholds are first guesses
    (marked as a shortcut in the code) until the hand-labelled check.
13. Live read of 4 sites (network back): Craigslist sharp/calm, Linear soft/square images/expressive (dark),
    Stripe soft/rounded/continuous/calm, Duolingo soft/square/alternating/calm. Craigslist and Linear look right;
    Stripe "calm" and Duolingo "square images" are doubtful, to be checked against hand labels.
14. `run_eval.py` now reports sameness over the 8 varied choices (footer left out), same-family vs cross-family
    pairs, the most common share per choice, presets used and the model's changes. On run 8 it gives 0.659 across
    all pairs: the "before" number. Evaluation run 9 started.

**Status** Open (KI-29), being fixed by D-239.

## 26. The user's reference site did not shape the design
**Symptom** Run 7, new "style reference" group: three café briefs pointing at Craigslist (square, plain), Linear
(dark, pill buttons) and Stripe (small corners). Craigslist and Stripe both came out **round**; Linear came out
**sharp**. The opposite of the sites.

**Steps**
1. Added the reference briefs (ref-01..03) to `scripts/eval_briefs.json` as new ids, which the set's rules allow.
   First check: read all four candidate sites with `python -m agents.reference_style`; all four read.
2. First attempt at adding them rewrote the whole file in a different JSON layout (546 changed lines). Restored
   it and appended the three entries in the file's own layout (11 lines). Raised the test's limits to 30 briefs
   and 9 groups.
3. Looked at the planner code and saw `_text_context` passes `style_notes` but not `style_reference`. **Wrong
   lead**: that is the text-writing call. The site-design call uses `_brief_view`, which dumps the whole brief,
   reference included.
4. Traced one run per site (patched the runner to print the frozen brief). The reference did reach the planner
   but only carried `site, feel, dark, heading_font`, with **no corner radius**.
5. Found why: the radius is read only from buttons with a filled background (for the theme). Craigslist's and
   Linear's buttons are text-only or outlined, so there was nothing to read.
6. Fix part 1: the reader also measures `corners` (sharp, soft or round) from every button, pill shapes counting
   as round; the theme keeps its filled-button radius. The brief carries `corners`, and the prompt says to use it
   as given. Test: square text buttons give sharp, pill buttons round, a 4 px filled button soft.
7. Re-ran the reference briefs: Stripe read "soft" and the model **still chose round**. So the prompt is not
   enough.
8. Fix part 2 (D-238): code applies the measured corners to the plan (`assemble._follow_reference`), and sharp
   corners also give square images. The rest of the direction stays the model's. Test: a brief with
   `corners: sharp` gives a sharp plan and keeps the model's hero layout.
9. Live re-run: the brief had **no reference at all**. Reading Stripe directly timed out, so the network had
   dropped the site read (issue 29), not the code.

**Fix** D-238.

**Checked** Unit tests (reader and plan); full suite passes except the 62 tests that need the test database.

**Status** Fixed in code. The live check is still to do, once the network is stable.

## 25. The model chose nearly the same design direction for every site
**Symptom** Group 2 evaluation (run 6), the new sameness score: 83% of the direction was the same between
different businesses.

**Steps**
1. Added the sameness score to `run_eval.py`: sections (component + variant) and direction compared between
   plans of different briefs in the same group.
2. Variants alone cut section sameness from 0.487 to 0.365. The direction, though, stayed nearly fixed.
3. Gave the team three options (code-seeded, per business type, three to pick from). The team chose D-237: the
   user's style reference leads.

**Fix** D-237. Continued in issues 26 and 27.

## 24. A home page ended without a search description
**Symptom** Run 6, content-01: check 17 failed (no search description).

**Steps**
1. The description had broken a text rule, and optional text that breaks a rule is blanked, not rewritten.
2. Search titles and descriptions were counted as optional.

**Fix** They are now required text, so they go to the rewrite round (`texts.required_slots`).

**Checked** Run 7: no check-17 failures in 81 runs.

## 23. Next.js 16.4.0 had a known security vulnerability
**Steps** Seen in the preview's dev-server warning, then confirmed for the pinned version; the site template and
FORGE's own studio were moved to 16.4.6, and both build. **Fix** D-235 (KI-26).

## 22. The full-run tests broke when the build step was async
**Steps** The new `build_site` step was async. The tests run the graph synchronously, so they could not call it.
The server already runs steps in threads, so async gave nothing. **Fix** The file store and the step are
synchronous (D-236).

## 21. Installing Next.js inside WebContainers never finished
**Steps**
1. Three tries in the app's built-in browser, each more than 10 minutes with no end.
2. Same test in Chrome: boot 10 s, install 74 s, page served at 90 s with `next dev --webpack`. So the problem
   was the built-in browser, not WebContainers.
3. The package snapshot (290 MB raw, 64 MB compressed) has to be made inside a WebContainer.

**Fix** The preview stays on WebContainers, tested in Chrome (D-232, KI-27).

## 20. Node crashed at start in the build folder ("CSPRNG assertion failed")
**Steps** The worker strips the environment so no secrets reach a build. On Windows that also removed
`SYSTEMROOT` (names are upper-case there), which Node needs for random numbers. **Fix** The worker keeps the
system variables Node needs and nothing else (D-231).

## 19. `next build` refused the shared packages
**Steps** Builds link to the template's `node_modules` instead of installing. Turbopack refused the link: "symlink
target leaves the filesystem root". **Fix** The worker widens Turbopack's root to the folder holding the build
and the template (`FORGE_TURBOPACK_ROOT`, never set on a published site) (D-231).

## 18. The catalogue imported 9 shadcn parts that did not exist
**Steps** Building the site template, the 49 components failed to type-check: they were written against
shadcn/ui without its files. **Fix** The 9 parts were written into `site_template/components/ui/`; all 49
type-check (D-235).

## 17. A paragraph input `cta_body` failed "a button must start with a verb"
**Steps** Seen in the OpenRouter run (personal-02). Any input name containing "cta" was treated as a button.
**Fix** Only inputs named like a button (`ctaText`, `buttonLabel`) (D-223, KI-21).

## 16. Good plans failed because the hero "did not say what the business offers"
**Steps**
1. Baseline run 3: all 5 failures were this rule.
2. Causes found one by one: plurals matched badly ("classes" did not match "class"); vague briefs gave few
   business words; one miss ended the whole run.
3. Plural stems added; must-feature names count as business words; after the rewrite, a miss becomes a note on
   the plan screen, not a failure.
4. A follow-up spot check found issue 10.

**Fix** D-223 (KI-20). **Checked** Run 5: 100% correct.

## 15. One model reply ran to 131,072 tokens
**Steps** OpenRouter run: no output limit was set. **Fix** Every reply capped at 32,768 tokens (D-223, KI-23).

## 14. Data links written as `service_id -> services` failed check 9 every fix round
**Steps** OpenRouter's MiMo wrote links in its own format and repeated it in every fix round. **Fix** Code reads
the entity name from the link (D-223, KI-22).

## 13. OpenRouter's MiMo dropped must sections and was 2.8× slower
**Steps** Run 4 against run 3: same correct rate, weaker plans, 3× cheaper. **Fix** Gemini stays the default;
OpenRouter is a one-line switch (D-218).

## 12. A Phase 2 test fix was rejected by the strict guard
**Steps** The test's patch added a booking form without the data it posts to, which is a new failing check: the
guard was right. **Fix** The test patch carries the data too (D-214, D-220).

## 11. Search heads and the 404 page failed check 4 ("not a catalogue component")
**Steps** `SeoHead` and `NotFoundPage` are placed by code, not taken from the catalogue. **Fix** Check 4 accepts
parts that code places (D-221).

## 10. "menus" was not read as "menu"
**Steps** Found in a spot check after issue 16's plural rule: the rule skipped every word ending in "-us".
**Fix** A short list of real "-us" words instead (D-223).

## 9. 71 of 72 evaluation runs failed with "GOOGLE_API_KEY is set"
**Steps**
1. Run 2 was invalid: every run but one stopped at the first call.
2. Found that the Google SDK sets `GOOGLE_API_KEY` for a moment while it builds a Vertex client; a parallel run's
   safety check saw it. Two studio users at once would have hit it too.

**Fix** Clients are built one at a time behind a lock (D-218).

**Checked** 40 clients from 8 threads; run 3 valid.

## 8. The spending cap did not work inside Planning
**Steps** A Phase 1 test showed Planning saw a full budget: the planning subgraph never receives the run's total
(on purpose, issue 2). **Fix** The retrieval step hands Planning what was already spent (`spent_before_usd`,
D-216).

## 7. Valid runs ended after confirmation
**Steps** The 2026-11-08 audit listed several causes:
- tests over the cap of 15;
- extras over the 10-page cap;
- Urdu or emoji custom features colliding on one id;
- "Open job positions" read as a POS system;
- six owner lists merged into one form field.

**Fix**
- no page or test cap;
- whole-word matching;
- ids from item ids;
- one form field per component;
- a strict fix guard.

(D-212 to D-214)

## 6. Good first designs failed check 8, then fix rounds wrecked them
**Steps** Live studio runs (bakery, salon) showed two problems:
1. The model left gaps in the data contract.
2. Flash fix rounds rewrote whole plans, leaving one hero section or no sections.

**Fix**
- code completes the data contract;
- the Pro model does fixes;
- a fix that adds problems is thrown away.

(D-209, D-211)

## 5. Home planned at `/home`, and both fix rounds kept it
**Steps** The model was told the exact error and ignored it twice. **Fix** Code always puts Home at `/` (D-210).

## 4. Hydration error in the studio
**Steps** Reported by a user; traced to a browser extension adding attributes to `<body>`.
**Fix** `suppressHydrationWarning` on `<body>` only (D-208).

## 3. "Not waiting for a confirmation" after a backend restart
**Steps** The restart cut the run while the screen still showed the old state. **Fix** After a 409 the studio
reloads the real state (D-207).

## 2. Model calls counted twice (7 instead of 5)
**Steps** The planning subgraph returned the whole run's usage total, which was added again. **Fix** Planning's
input schema leaves `usage` out (D-206).

## 1. A crash lost a run, and a second browser could start a competing website
**Steps** Crash test: runs lived only in memory. **Fix** Runs saved in PostgreSQL every step, resumed at start-up,
one website per project (D-197 to D-200).
