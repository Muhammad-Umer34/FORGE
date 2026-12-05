# Agent flexibility plan (read-only audit, 2026-12-05)

Muhammad's point: if code decides everything, what are the agents for? This plan lists where FORGE is rigid, what could
become an agent decision, what must stay code, and what is realistic before the demo on Monday 2026-12-08.
Nothing here has been changed in the code. (Saved here because `/mnt/project-files/plans/` does not exist on this machine.)

## 1. The principle, and what it already does

**Agents propose, code verifies.** A model may choose a shape; code checks it against rules and gates, and a wrong answer
is refused, repaired once or twice, or replaced by a safe fallback. Today the models already do: the clarifying questions,
the site design (`design_site`), the data design (`design_data`), every text (`write_texts`), the plan fixes (`fix_plan`),
and the only model-written code, the custom parts (`agents/frontend_generator/custom_writer.py`, up to 5 per site, 3 at once,
checked by the type check and build gate in `agents/frontend_generator/gate.py`). A normal build costs about 8 model calls
(measured: booking-01 was $0.03, see the worklog); the budget cap per build is $1.

The rigid places are where the models can only *choose from a menu code wrote*. Each friend-test problem was a case the
menu did not have.

## 2. The ten biggest rigid places

| # | Where | File(s) | What it forces |
|---|---|---|---|
| 1 | 14 data patterns (contact, appointments, table reservations, rentals, classes, events, orders, quotes, catalogue, posts, applications...) | `components/data_patterns.json`, `agents/planning/data_patterns.py` | Every site's data is one of these recipes plus up to 3 extra record types and a few extra fields. A branch, a ticket type or a size/variant has no home. |
| 2 | 46 catalogue components with fixed props | `components/components_catalog.json`, `components/component_needs.json`, `agents/catalogue.py` | A section is one of 46 parts; anything else becomes a custom part. |
| 3 | The code-built form, one widget per field type | `site_template/components/DataForm.tsx`, `agents/backend_generator/agent.py` (`form_specs`) | Fields are text, number, date, choice, list and so on; no sizes picker, no ticket quantity per type, no two-step form. |
| 4 | The business details form and its checks | `agents/content_merge/form_handler.py`, `agents/planning/content_schema.py` | Widgets and validation are fixed (this is why "5 pm to 2 am" and "no phone" each needed a code change). Phone is required by the form even for a business with no phone. |
| 5 | Opening and booking hours | `form_handler.py` (`_hours`), `agents/database_generator/compile.py`, `backend/services/site_data.py` (`DEFAULT_HOURS`) | Booking hours cannot pass midnight (KI-48); one hours shape for everyone; no per-branch hours. |
| 6 | Order flow | `components/OrderRequestForm.tsx`, `DataForm.tsx`, cart (D-283) | One flow: items, quantity, details. No sizes, no extras, no delivery fee, no payment. |
| 7 | Theme presets | `components/theme_presets.json`, `agents/theming.py` | 8 personalities, 12 hue families, 25 font pairs; the user's colour is exact only since D-280, fonts only from a 45-name list (KI-50). |
| 8 | Fixed layout parts and design direction presets | `agents/planning/fixed.py` (navbar, footer, hero, page header), `agents/planning/direction.py` | Every site has the same frame; the model picks a preset and variants, not new structure. |
| 9 | Site data screens and the owner's order/booking views | `frontend/src/components/projects/SiteData.tsx`, `backend/routes/owner_data.py` | The owner sees one table view per list; no custom summary (today's takings, this week's bookings). |
| 10 | The refusal list ("unsupported") and fixed limits | `agents/state.py` `Limits` (5 custom features, 3 custom record types), the unsupported list in the clarification agent | Whatever is outside the menu is refused or reduced to the nearest part instead of being built. |

Also worth knowing: the data design is deliberately the most locked part (D-242): models choose recipes and add fields
from fixed types, because wrong table shapes were the most expensive failures.

## 3. Which should become agent decisions, and which must stay code

**Must stay code (never given to a model):** SQL and schema generation, ownership and 404 rules, authentication, input
validation at the server, WCAG contrast and token generation, file paths and imports of generated files, the build/type
gates, sample-row clean-up, cost and budget caps, anything that touches money, passwords, secrets or other users' data.
Reason: a wrong answer here is a security or data-loss bug, not a bad-looking page.

**Can become agent decisions, each behind a code check:**

| Decision | Who proposes | Code check that makes a wrong answer harmless |
|---|---|---|
| Extra fields and field widgets for a form (a "sizes" choice, a "branch" choice, "no phone") | planner (`design_data`), from a bigger menu of types | `data_edits.py`/`check_plan` validate names, types, limits; the server's zod and SQL checks stay |
| Which fields are required, and the form's wording | planner | form spec rebuilt by code; required fields still enforced server-side |
| Opening-hours *shape* (overnight, split shifts, per branch) | planner picks a shape name from a short list of shapes code understands | the hours check and DEFAULT_HOURS fallback; the planner only chooses, code stores and displays |
| Order flow (sizes, extras, notes per line, pickup or delivery) | planner chooses options of the orders recipe; a custom part may write the menu card | line items still go to `order_items`; the live integration check submits a test order |
| Sections that are not in the 46 parts | custom-part writer (already exists) | type check + build + the integration link check; fallback section if it fails |
| Theme: personality, mood and font from a description or website | already a model/reference step; widen the allowed menus | contrast enforcement by code; font must be in the Google list |
| Business-specific copy and which sections matter | already planner | length limits and slot checks |
| Repairs: when a gate fails, a *fixer agent* proposes a patch for the failing part | fixer (exists as `frontend_fix` task) | the same gate must pass again; at most 2 rounds, then the safe fallback |

## 4. Ten unusual requests: what happens today, what a model could write safely

(T = today, M = what a model could safely propose behind the gate)

1. **Overnight restaurant (5 pm to 2 am).** T: works for the business hours form (D-278); booking hours cannot pass midnight (KI-48). M: choose the hours shape; code generates the database rule for it. Needs a code change to the rule generator, so partly code.
2. **Salon with two branches.** T: no concept of a branch; the planner can add one extra record type and a field, but forms and hours do not use it. M: add a `branches` list and a `branch` choice to the form; hours per branch. Needs the form and availability code to read it: medium.
3. **Shop with sizes and variants.** T: a catalogue item has one price; the cart (D-283) has no size. M: extra field "size" with options on the item and on the order line. The recipe has a `chosen_option` text field on order items, so the data side partly exists. Low to medium.
4. **Event tickets.** T: the `events` recipe takes registrations, not ticket types or payment. M: ticket types as a list with capacity; code enforces capacity (rule `capacity` exists). Low.
5. **Rental booking.** T: `rentals` recipe covers date ranges. Works for the basic case; deposits and "item is out" are not modelled. M: extra fields. Low.
6. **Business with no phone.** T: the form requires a phone; the contact sections show a blank. M: planner marks phone not needed; code removes it from the form and sections. Low, but needs the "required" flag to be plan-driven.
7. **Clinic with doctors and a waiting list.** T: `appointments` plus staff works; no waiting list except for classes. M: add a status and a field. Low.
8. **Bilingual site (English and Urdu).** T: one language; right-to-left not handled. M: texts in two languages written by the planner. High: layout direction, fonts.
9. **Subscription or membership signup with plans.** T: `applications` or `lead_capture` only; plans are text. M: a plans list plus a choice field. Low.
10. **A site whose main feature is a calculator or a quiz.** T: becomes a custom part (written by the model, gated). This already works and is the best example of the principle.

## 5. Ranked places to open up, and the first three

Ranked by value for the demo and the report, then by risk:

1. **Form fields and widgets driven by the plan (#3, #4, #6 above)**: a "not needed" flag for standard fields (phone, email) and a bigger set of field types the planner may add (size, quantity, choice with options, number with unit). Value: high, covers cases 2, 3, 4, 6, 9. Cost per build: no extra model call; the planner already designs data. Risk: low, because every new field still goes through `check_plan` and the server checks.
2. **Order and menu options (#6)**: let the planner add per-item options (sizes, extras) that the cart and the order line understand. Builds on D-283 and the `chosen_option` column. Cost: no extra call. Risk: low to medium (needs cart and form changes).
3. **A fixer step for failed gates (#8 in section 3)**: when the integration or build gate fails, give a model the error and the failing file once. Value: fewer "FORGE bug" stops during a demo. Cost: +1 call only on failure (about $0.01 to $0.05). Risk: low, because the same gate must pass.
4. Hours shapes including branches (#5): medium value, medium risk (generated database rules). After the demo.
5. Wider theme menus (#7) and layout variety (#8): visual value, low risk, but not about edge cases.
6. Owner dashboards with custom summaries (#9): later.
7. The unsupported list and limits (#10): raise the 5-custom-feature limit carefully; each extra part is a model call plus a build.

## 6. What is realistic before Monday 2026-12-08

- **Yes, small and safe (about 1 to 2 days):** the "field not needed" flag (no phone), a few more allowed field types, and sizes as an order-line option. These are plan changes plus tests, no new model calls, no migrations.
- **Maybe (about 1 day):** a fixer retry for a failed gate, with one test that breaks a part on purpose.
- **After the demo:** hours shapes and branches (touch generated SQL), bilingual sites, owner dashboards.
- **Not recommended before Monday:** letting a model write data tables, SQL, or form validation directly. One mistake there loses data or opens a security hole, and it is hard to explain in the report.

Cost per build today: about 8 calls, a few cents to about $0.10 depending on custom parts. Items 1 and 2 add no calls. The fixer adds calls only when something fails. Every additional custom part adds one call of roughly $0.01 to $0.05 plus a build.

## 7. How to test flexibility (automatically)

Make an "unusual requests" set in `tests/` (like `test_eval_set.py`): the ten requests above, each with a sentence of what the site must contain. For each: run the planning step with a recorded or live model, then assert with code:

- the plan passes `check_plan` with no leftover issues;
- the form spec has the expected fields (or lacks phone for request 6);
- the generated site passes the type check (`build_worker`) and the integration link check;
- the database gate and the backend gate pass on the plan's storage;
- a test order or booking is saved through the site's own route (the live check already does this).

Run it two ways: offline with recorded model answers (free, every commit), and live (a few cents per request) before the demo. Report pass counts per request; failures are listed with the gate that caught them. This shows the supervisor that flexibility is measured, and that the code, not the model, decides what is accepted.

## 8. Honest risks

- More model decisions means less predictable output: the same request can build differently twice. Keep temperature and the "same plan, same files" rule for the code parts.
- More calls cost more and take longer; a build is already several minutes. Every added call must be justified by a case it fixes.
- Harder to explain in the FYP report: "agents propose, code verifies" is explainable, but only if each opened place has its gate named. Do not open a place without a gate.
- A bigger menu is not unlimited flexibility. Some requests (payments, real-time chat, bilingual layout) will still be refused or reduced. Say so in the demo rather than promise "everything".
- Models still cannot be trusted with anything that changes data shape after launch, ownership, or secrets. That stays in code on purpose.
