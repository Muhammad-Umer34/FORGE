# Plan: FORGE must build what the owner asked for (request fidelity)

Status: draft for review, 2026-12-05; reviewed and revised 2026-12-06 (see the changelog at the bottom). Nothing is built
yet. Branch when built: `request-fidelity`. New decisions take numbers from D-288 on.

## 1. The problem (what happened)

The owner typed one request:

> "I want a website for my restaurant; I have two branches and I want to offer delivery within a radius of 5 km and
> takeaway; I want to display my menu, business hours and a form for customers where they will add their reviews, and we
> have to show our customers' reviews that we got so far; my menu is based on different categories with multiple items in
> each category; for each menu item there should be an option to make it unavailable so it does not appear on my site
> while its status is not available."

The owner had answered the clarification questions in that prompt. What FORGE did on its review (confirmation) screen:

1. **"Allow menu items to be marked unavailable and hide them" was refused** as "Admin screens are out of FORGE's scope. Instead:
   changes are requested through FORGE as a revision." (capability `admin-dashboard-cms`). This is wrong: FORGE already
   supports it **when the menu is a Site data list**. A menu section is bound to the site's catalogue table that has a
   money field (`agents/backend_generator/site_lists.py`, D-268). That table has a hide tick box: `visible` ("Shown on the
   site") in the `catalogue` recipe, or `available` in the `orders` recipe's `catalogue_items`
   (`components/data_patterns.json`). `backend/services/site_data.py` `list_public` leaves out any row whose `visible`,
   `available` or `open` boolean is false (`HIDDEN_FLAGS`). The owner switches it in Site data. If the plan has no
   catalogue table for the menu, the menu is static business-details content and there is no switch, so the fix must
   also make sure a menu with this clause gets a catalogue recipe.
2. **"A form where customers add reviews" was refused** (capability `user-generated-content`, whose first listed phrase is
   "let visitors post reviews"; its reason says "visitors cannot publish content"). Only the display of reviews was kept.
   This refusal follows the current product rule; it is a missing feature, not a misreading. There is no data recipe
   for reviews, and the `testimonials` component is owner-supplied content only (its catalogue description says
   "visitors cannot submit reviews here").
3. **"Two branches" became a note, not a decision**: capability `multiple-branches-locator` says "location-map shows one
   address... Confirm how the component handles this." Its `"tier": "partial"` is **ignored by code**:
   `agents/catalogue.py` does not load `tier`, so a partial capability is treated exactly like an unsupported one, and,
   because the item is not core, its alternative (`location-map`) was never added to the site.
4. **"Delivery within 5 km"** produced nothing visible. `maps-advanced-services` does list "delivery radius calculator" and
   "distance from my address", but `unsupported_summary()` shows the model only the first 4 phrases of each capability,
   so the model never saw them. The clause most likely became a `kind: "content"` item and went into
   `brief.content_notes`, which the confirmation screen does not show at all (`confirmation_payload` has no content notes).
   (Not verified: the run's stored intake output was not available to this review.)
5. **The suggestion list** offered "Location map" even though the request names two branches. Cause in code:
   `grounding.propose_extras` excludes only features already on the site, and `location-map` was not on the site
   (point 3). "FAQ accordion" and "Social media links" were not mentioned by the request; suggesting them is allowed by
   the rule in 3.6, so only the map suggestion was wrong.

Common cause: **the intake model sees a truncated unsupported list (`phrases[:4]`, no reason text) and a feature list with
3 example phrases per feature, and maps by loose meaning.** Where the list is wrong or too coarse (admin panel vs an owner
toggle; "reviews" read as one thing), a supported request is refused, and a half-supported one is silently halved.

What already exists (and the plan builds on, not beside): intake returns `items` (one per distinct wish, each with the
exact `evidence` words, checked by `grounding.evidence_found`); each becomes a `RequestedItem` with a `resolution`
(`feature | custom | unsupported | noted | dropped_by_user`), and `brief.code_checks` refuses a brief while any item is
`unresolved` or `ambiguous`. So "every extracted item has a result" is already enforced. The gaps are: (a) nothing checks
that the items cover the whole request, (b) `noted` content items are invisible to the owner, (c) partial capabilities
are not built, (d) the model review (`check_brief`, BriefReview) only runs when `risk_flags` is non-empty, and its prompt
counts everything under NOT INCLUDED as covered, so it cannot catch a wrong refusal.

## 2. Principle

**Every clause of the request ends in exactly one of: built, built in a reduced form (and said so), or not built (and why).
Never silently dropped.** Agents propose, code verifies: the model splits the request into items; code checks the items
against the request text and against the final brief.

## 3. What to build

### 3.1 Fix the wrong refusals and the hidden phrases (small, offline)
- Item availability is a catalogue feature ability, not a new kind of list. There is no "supported capability" file;
  supported wishes are catalogue features with `userPhrases`. Add phrases such as "mark items unavailable", "hide sold
  out items", "out of stock" to `menu-catalog-grid` and `product-card-grid` in `components/components_catalog.json`, in
  the **first three** places (`feature_summary()` shows only `user_phrases[:3]`).
- Remove the conflict: `inventory-delivery-tracking` lists "out of stock indicator"; reword it to stock **counts**
  ("stock levels", "real-time inventory", "how many left"), so "out of stock / unavailable" is not refused.
- Narrow `admin-dashboard-cms`: back-office screens, logins and dashboards, not "the owner switches one row on or off".
  Change its `alternativeText` to name Site data ("You change your lists, prices and availability in Site data").
- `unsupported_summary()`: give the model every phrase plus the `reason` (about 30 lines x ~120 chars; well within budget)
  instead of 4 phrases. This is what makes "delivery radius calculator" visible.
- Load `tier` in `catalogue.Capability`; a `partial` capability whose alternative is a catalogue feature adds that
  feature as a match (`source="user_stated"`, `limitation=reason`) for core and non-core items alike, and the item shows
  as "reduced" (3.2). Today only core items reach question D and only then get the alternative.
- When the menu feature is on the site and an item says items can be hidden/unavailable, the planner must use a
  catalogue recipe for the menu (so the switch exists): add this as a planning check, using the item's feature id.
- Bump `PROMPT_VERSIONS["intake"]`.
- Tests (offline, `fake_model` as in `tests/test_clarification_flow.py`):
  - code check: no phrase of any feature's `userPhrases` is also (whole-word, `_phrase_in`) a phrase of an unsupported
    capability; run over the real JSON files.
  - `unsupported_summary()` contains every phrase and the reason.
  - a `partial` capability item adds its alternative feature and is not in `brief.unsupported` as "not built".
  - an intake output with the availability item mapped to `menu-catalog` gives no limits card, and the plan gets a
    catalogue table with a hide flag.
  These prove the code given an answer; only the live trial in 4 proves the model now answers right.

### 3.2 Request coverage on the existing items (the main fix)
Build on `RequestedItem`, not a second list:
- **Coverage check by code** (new, in `grounding`): split the request into clauses by code: `;`, `.` and newlines,
  then commas only when a part is over ~120 chars (no splitting on "and"). A clause is covered when at least one item's `evidence` overlaps it (same word test as `evidence_found`).
  Uncovered clauses go back to the intake model **once** ("these parts of the request have no item"), using the same
  IntakeItem schema; anything still uncovered becomes an item with `resolution="noted"`, `resolved_to="not_understood"`
  so the owner sees it. One extra call at most, only when a clause is uncovered.
- **Ledger on the brief**: `ClarifiedBrief.requests: list[RequestOutcome]` built by code from `c.requested_items`:
  `{item_id, asked (user's words), outcome: built | reduced | not_built | noted | removed_by_you, feature_id?, note}`.
  `reduced` = partial capability or a feature with a `limitation`; `noted` content items are listed here too (today they
  vanish into `content_notes`).
- **Confirmation screen**: `confirmation_payload` gets `requests`; `frontend/src/types/request.ts` and
  `frontend/src/components/clarification/ConfirmationPanel.tsx` show one line per request, built ones folded, reduced and
  not-built ones open with their note. The existing `limits_notice` stays as the detail for not-built items (no second
  card for the same thing).
- **Code check** in `brief.code_checks`: every item has an outcome, and every `built` outcome's feature is in
  `brief.features` with priority `must` (so planning check 3 then guarantees a section for it).
- **Review call**: change REVIEW_SYSTEM so NOT INCLUDED items are checked too ("was this refused although the brief or
  FEATURE LIST could do it?" -> a new `wrongly_refused` list shown under please_check), and run it whenever the brief has
  any not-built item, not only when `risk_flags` is set. One call, already budgeted (D-126).
- **Edits keep the ledger**: `apply_confirmation` already marks items `dropped_by_user` when their feature is removed;
  extend it so (a) items reached through an accepted alternative are dropped too, and (b) an added item whose evidence
  overlaps an existing `unsupported` item replaces it (the owner typing "menu availability is possible, keep it" must
  not leave both a not-built and a built line). New items keep numbering (`i{n}`); `c.check = None` already forces a
  fresh check.
- **After the brief is frozen** the ledger does not change; plan-screen edits (`agents/planning/data_edits.py`) cannot
  remove a `must` feature (planning check 3), so a built clause keeps its section. The plan screen may show "request ->
  section" via `BriefFeature.requested_item_id`; optional, not needed for "done".
- Tests: coverage split on the restaurant request (each of its clauses maps to an item in a recorded intake output);
  an uncovered clause triggers exactly one follow-up call and then a `not_understood` line; edit replace/drop cases;
  confirmation payload has one `requests` line per item; review runs when a not-built item exists.

### 3.3 Several branches
- Intake: new `IntakeOutput.branches: list[str]` (branch names or areas as written; "two branches" with no names gives
  `["Branch 1", "Branch 2"]` by code from a count field `branch_count: Optional[int]`). Carried to
  `ClarifiedBrief.branches` the same way `service_areas` is (D-269), capped at 5; over 5 is a `reduced` outcome.
- Catalogue: change `multiple-branches-locator` to `tier: "supported"` behaviour by removing it from the unsupported list
  (or keep it only for "store locator"/"find the nearest branch", which really are not built: one map per branch, no
  nearest-branch search).
- Planner: with N branches, plan N `location-map` sections. Two blockers in code must change:
  - planning check 3 refuses the same feature twice on a page: allow it for `location-map` when `len(brief.branches) > 1`
    (or put each branch on the contact page and say so in the check).
  - `content_schema.content_key` gives `address`, `map_embed_url` and `business_name` one shared form key (catalogue
    `content_key` wins), so every branch section would show the same address. Per-branch sections need keys
    `address_branch_2`, `map_embed_url_branch_2` (first branch keeps the plain keys so a one-branch site is unchanged),
    with form labels "Address (Gulberg branch)". `business_name` stays shared; the branch name goes into the section's
    title copy. `hours` stays one shared field unless the request says the hours differ (lazy default; note it in 3.2 as
    "reduced: one hours table for both branches").
  - check the business details form (`tests/test_content_form.py`, `site_lists.owner_fields`) and sample content still
    work with suffixed keys.
- Tests: brief with 2 branches -> 2 location sections, distinct form keys, plan checks pass; 1 branch -> unchanged keys;
  6 branches -> 5 sections and a reduced line.

### 3.4 Delivery area and takeaway
- "Delivery and takeaway" is already supported: the `orders` recipe has switch `fulfilment` (pickup / delivery / both),
  which today is **asked** again (ask: true). Intake should fill `data_choices["orders.fulfilment"]` when the request
  states it (new `IntakeOutput.fulfilment: Optional[Literal["pickup","delivery","both"]]`), so `slots` skips that
  question (it already skips switches present in `data_choices`).
- The radius is a reduced feature: new `IntakeOutput.delivery_radius_km: Optional[float]` -> `ClarifiedBrief`.
  The planner's text writer puts "We deliver within 5 km" in the order form's subtitle copy (no new component prop and
  no new content key); a plan check confirms the number appears in that copy. Outcome `reduced`, note: "FORGE does not
  check the customer's distance; the notice is text only." (reuses the `maps-advanced-services` reason).
- Named delivery places still use `service_areas` (D-269); a radius does not create an area choice.
- Tests: intake output with both -> no fulfilment question; radius -> reduced line and the subtitle check.

### 3.5 Customer reviews form with the owner's approval (largest; after the demo if time is short)
The plan's earlier "about a day, reuse the hidden-flag rule" does not hold. In code today:
- `site_data.list_public` serves only `catalogue`/`setting` tables; integration checks I2/I3/I5
  (`agents/integration/checks.py`) require POST routes on `submission` tables and GET routes on `catalogue`/`setting`;
  the backend gate checks public lists only for those roles; DB grants for delete are by role too.
- Submission fields named `name`/`*_name` are marked personal by code (`data_patterns._PERSONAL`) and personal fields are
  never listed, so the reviewer's name would not show.
- `site_lists` binds only catalogue tables with a money field to a section; `testimonials` would not be bound.
Design: a new recipe `reviews` with one `submission` table (`display_name` marked `public: true`, `rating` 1-5,
`comment` max 1000, `approved` boolean default false, status flow pending -> approved / hidden), plus:
- `list_public` allows a `submission` table that has an `approved` boolean, listing only `approved IS TRUE` rows and only
  non-personal or explicitly public fields; integration checks and the gate learn this one exception (the gate also
  checks that an unapproved row is not listed).
- `site_lists` binds `testimonials` to that table (quote <- comment, author <- display_name, rating <- rating).
- The `user-generated-content` capability loses "let visitors post reviews" and "rate and review form"; its reason
  becomes "visitors can submit reviews that the owner approves; comments, forums and visitor posts are not built".
- Spam: the existing site-form limits; no links allowed in `comment` (a format check).
Estimate: 2-3 days (recipe, site_data, integration checks, gate, site_lists, testimonials binding, tests). Until it
lands, the ledger shows the clause as `not_built` with the honest reason and the contact form as the alternative.
- Tests: recipe expands; a pending review is not listed; an approved one is, without personal fields; integration
  checks pass for the reviews routes; the capability list no longer refuses "a form where customers add reviews".

### 3.6 Suggestions that respect the request
- `propose_extras` also skips: features that are alternatives of any item in the ledger (`alternative_feature_ids`), and
  features whose `user_phrases`/`keywords` match words in an item's evidence. With 3.1 (partial adds `location-map`)
  the map is on the site and is not suggested anyway; this rule is the safety net.
- Test: the restaurant intake output gives no "Location map" or "Business hours" suggestion.

## 4. Order and cost
1. 3.1 (wrong refusals, full phrase list, partial tier): about half a day, offline.
2. 3.2 (coverage check, ledger on the brief, confirmation screen, review change, edits): about 1 day including the
   frontend panel. One live trial with the restaurant request (about $0.10) after approval; also add the request to
   `scripts/eval_briefs.json` so later runs repeat it.
3. 3.4 (fulfilment from the request, radius notice): about 3 hours.
4. 3.3 (branches: intake field, check 3 exception, per-branch keys): about half a day.
5. 3.6: about 1 hour (most of it is done by 3.1).
6. 3.5 (reviews): 2-3 days. Not before the demo if time is short; the ledger will show it honestly as not built.
Re-run the full offline suite after each step; one live trial after 3.2 and one after 3.3/3.4.

## 5. Done when
The restaurant request above, run end to end, shows: menu availability supported (a Site data hide switch on the menu
list); two branch location sections with their own addresses; no fulfilment question asked; a "within 5 km" notice with
a clear "text only" note; reviews shown, and either the reviews form with approval (if 3.5 is built) or an honest
not-built line; every clause of the request listed on the confirmation screen with its outcome; no suggestion that the
request already covers. Full offline test suite green; live trial results saved next to `tests/_live_results.json`.

## 6. Risks
- A ledger could make the confirmation screen long: one line per request, built ones folded.
- The code split of clauses is crude (punctuation); it can over-split and trigger the one follow-up call needlessly.
  Cost is capped at one call; watch the live trial.
- Showing all unsupported phrases and reasons makes the intake prompt longer; still small, but it may shift other
  mappings. Re-run the existing live intake tests (`test_live_*` in `tests/test_clarification_flow.py`) once.
- Changing the review prompt to look at refusals may make it flag correct refusals ("payments"); its findings are only
  shown, never applied (D-141), so the cost is noise, not wrong builds.
- Per-branch content keys change the business details form; existing projects keep plain keys because branch 1 keeps
  them.
- The reviews recipe lets strangers write text on the site: approval is required, length limits, no links, and the
  existing form rate limits apply. It also adds the first exception to "visitor tables are never listed": the gate test
  must prove unapproved rows and personal fields stay private.
- The intake model may still split badly; the coverage check proves every clause has an item, not that the item is right.

## Review changelog (Opus 5.5)
1. Problem 1 corrected: the menu's hide flag is `visible` in the `catalogue` recipe and `available` only in the `orders`
   recipe, and it exists only when the menu is bound to a Site data table (site_lists.py, D-268). Added a planning check
   so this clause forces a catalogue recipe.
2. Problem 2 corrected: the refusal matched the current rule ("let visitors post reviews" is the capability's first
   phrase); it is a missing feature, not a misreading.
3. Problem 3 corrected: `tier: "partial"` is never loaded by `agents/catalogue.py`, and non-core unsupported items never
   get their alternative feature, which is also why "Location map" was suggested (problem 5).
4. Problem 4 corrected: the radius phrases exist in `maps-advanced-services` but are hidden by `phrases[:4]`; the clause
   likely ended in `content_notes`, which the confirmation screen does not show (not verified against the run's data).
5. Problem 5 narrowed: FAQ and social links are legitimate suggestions under the plan's own rule; only the map was wrong.
6. Added "what already exists": `RequestedItem` + `code_checks` already guarantee each extracted item has a resolution.
   3.2 rewritten to extend it (coverage check by code against the request text, `brief.requests`, confirmation payload,
   review prompt change, edit handling) instead of a parallel clause list.
7. 3.1: no "supported capability" structure exists; moved availability to catalogue `userPhrases` (first three, since
   `feature_summary` shows 3); added the `inventory-delivery-tracking` "out of stock indicator" conflict; full phrase
   list plus reason in `unsupported_summary`; load `tier`; prompt version bump; concrete offline tests.
8. 3.3: added intake/brief fields (the brief had no branch count), and the two code blockers: planning check 3 (same
   feature twice on a page) and shared content keys (`address`, `map_embed_url`) that would give both branches one
   address. Added tests.
9. 3.4: delivery/takeaway already exists (`orders.fulfilment` switch) but is asked again; fill it from the request.
   The radius goes into existing copy, not a new prop or key.
10. 3.5: re-estimated from about a day to 2-3 days; listed the code that blocks "reuse the hidden-flag rule"
    (`list_public` roles, integration checks I2/I3/I5, personal-name rule, `site_lists` money-field binding).
11. 3.6: gave the code cause and fix in `propose_extras`.
12. Order: 3.4 before 3.3 (cheaper, no planner change); 3.2 effort raised to include the frontend panel; eval-set entry
    and a second live trial added. Done-when and risks updated (crude split, longer prompt, review noise, key changes).
Not verified: the actual stored intake output and brief of the failing run (how the 5 km and reviews clauses were
itemised); whether `ConfirmationPanel.tsx` can fold lines without a layout change; the exact site-form rate limits on
generated sites (`backend/services/limits.py` covers FORGE's own routes; not traced to site routes).
