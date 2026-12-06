# Agent plumbing plan: custom data needs, built by the agents (draft 2, reviewed by Opus 5.5, 2026-12-06)

Muhammad's point: a model-written (custom) part is worth little if a person has to do the plumbing around it: the table,
the form that saves into it, the way the part reads rows back, the owner's screen to approve them. The agents should do
that, each owning its own part, and code should verify every part (**agents propose, code verifies**).

First case: **visitors submit reviews, the owner approves each one, Testimonials shows only approved ones.** Later cases
the same road must serve: product questions, a poll, event RSVP.

## 0. What Opus changed (all accepted)

1. No new `moderated` role (it would touch ~15 hard-coded `role == "submission"` places). **Reviews is a `submission` recipe** with a status `New / Shown / Hidden` and a `status_flow` rule. Its contract gains `public_status: "Shown"` and `public_columns: [...]`.
2. No `visible` column for approval (a visitor could POST `visible: true` and publish themselves). The status is never taken from a visitor.
3. Public read uses an **allow-list** (`public_columns`), not "not personal": check 24 makes `name` personal on submissions, so the old filter would drop the author, and any field added later would be public by default.
4. Public read filters `status = 'Shown'` exactly (`IS NOT FALSE` would show NULL rows) and `NOT is_sample`; reviews get no sample rows; newest first, 20 rows.
5. Per-table write bucket plus a cap on pending `New` rows. The "shared address / D-195" worry is restated: the site's server calls FORGE server to server and `_limited` counts per project, so one spammer can use the site's whole write allowance (orders and bookings share it). Per-visitor limits need the site to forward the visitor address: out of scope.
6. Cut: the `DataNeed` object, the separate "data agent", checks 30-33 (new checks start at **32**; 30-31 exist), the `useSiteRows` hook (model parts are client-side and barred from network calls, I9), the Day 4 waitlist (no moderation needed, fits `lead_capture`/`newsletter`), the Integration "remove it" step (owner uses Hidden; deleting stays refused), new Site data wording (rename the status options instead).
7. A custom part gets approved rows **as a prop**: the compiler reads the rows in the page as `compiler.py:458-462` already does.
8. Testimonials fields are `quote`, `author`, `role`, `rating`; map quote→comment, author→name, rating→rating, role unmapped. `rating` required 1-5 (the component shows 5 stars when empty).
9. Name the review form host on Day 1 (a catalogue component with `onSubmit`, or a form rule); the form states "Your name and review will be shown after approval" (`consent`).
10. Empty state: keep the typed reviews as a fallback; hide the section when both are empty.
11. Clarification reuses the existing Kind-R question (`slots.py:72`, KI-59) and splits `user-generated-content`: only "visitors post reviews" / "rate and review form" move out; forum and comments stay "Not possible".
12. Add `dangerouslySetInnerHTML` to `FORBIDDEN_IN_MODEL_PARTS`.
13. The claim "a per-row switch exists" was wrong: Site data approval reuses the status buttons it already shows for submissions (`SiteData.tsx:311-314`).
14. Update KI-57 and KI-59 when it lands. Demo is Monday 2026-12-08: Days 1-3 must stand alone.

## 1. Why it cannot be built today

| # | Bottleneck | Where |
|---|---|---|
| B1 | No reviews recipe | `components/data_patterns.json`, `agents/planning/data_patterns.py` |
| B2 | Public can read only catalogue/setting tables | `backend/services/site_data.py` `list_public` |
| B3 | Only the menu list binds to a section | `agents/backend_generator/site_lists.py`, `site_template/lib/site-lists.ts` (D-268) |
| B4 | A custom part cannot read stored rows | `agents/planning/assemble.py`, `custom_writer.py` |
| B5 | The wish is dropped as "Not possible" (KI-57) | `components/unsupported_capabilities.json` |
| B6 | Spam: one spammer can use the whole write allowance | `backend/routes/site_data.py` `_limited` |
| B7 | Checks know only recipe roles | `agents/planning/checks.py` |

## 2. The idea

`reviews` is a normal submission table, so visitors write through the existing public form path. Its contract also says:
the public may read rows whose status is exactly `Shown`, and only the columns in `public_columns` (name, rating,
comment; never email). The owner sets Shown/Hidden with the status buttons Site data already shows.

## 3. Who owns what

| Agent | Owns | Code verifies |
|---|---|---|
| Clarification | Notices the wish, asks one plain question (kind R), records the fact | Only the reviews kind is offered; forum/comments stay unsupported |
| Planner | Picks the `reviews` recipe and says which section shows it (Testimonials) | Check 32: public columns exist, never email/phone/address/url; fallback to old behaviour with a note |
| Database | Table, status column, no sample rows | Existing schema gate; contract carries `public_status`/`public_columns` |
| Backend | Public form route (limits, caps) and public read of Shown rows | Tests: New never listed, email never returned, samples never listed |
| Frontend | Testimonials bound to rows; typed list as fallback | Type check, build |
| Custom part (Day 4) | Receives rows as a prop | Gate rejects reading a non-public column |
| Owner side | Site data status buttons | Owner-words check |

## 4. Plan

**Day 1: data layer (no model, tests only).** `reviews` recipe (name text 60, rating number 1-5 required, comment long_text 1000, email optional personal, status New/Shown/Hidden, status_flow); `DataEntity.public_status/public_columns`; carried through `expand` and the compile contract; no sample rows; `list_public` allows a submission table only when it has `public_status`, selects only `public_columns`, filters status and `NOT is_sample`, newest first 20; per-table write bucket + pending cap; check 32; tests.

**Day 2:** `site_lists.py` second list kind, `COLUMN_FOR` quote/author/rating, typed list kept as fallback, compiler test, Site data status names in owner words.

**Day 3:** clarification split of `user-generated-content`, Kind-R question, heard line, plan-screen sentence, KI-57/KI-59 updated.

**Day 4 (after the demo):** a custom part receives rows as a prop; gate test rejects reading a non-public column; `dangerouslySetInnerHTML` forbidden.

**Day 5:** one paid restaurant run under $0.25 (needs Muhammad's word).

## 5. Cost, failures, tests

- Cost: no extra model call on Days 1-3; a custom reading part later is one writer call (~$0.04).
- Failures: an invalid declaration falls back to the typed list with a visible note; nothing silently dropped.
- Tests: backend tests on the throwaway database, compile test for bound Testimonials, recorded-output planner tests, a gate test for non-public columns.
- Out of scope: payments, owner replies, star averages, visitor images, email alerts, editing visitor text, per-visitor limits. No Supabase migration is applied without Muhammad's word.
