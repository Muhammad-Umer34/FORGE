# FORGE: Clarification agent quality plan

Team: Muhammad Sachal, Muhammad Qudama, Muhammad Umar. Based on main at commit 83feaa9.

## What is wrong today (found in the code)

1. Owner's words are thrown away after intake. Intake reads the request, but only features, areas and a few theme hints are kept. Anything else the owner said (notice time, "I only deliver", "within 5 KM", "two branches", the dishes they named) is lost, so later steps cannot use it.
2. Data questions ignore the request. slots.data_gap() asks every recipe switch marked ask unless the owner already answered that question. It never checks the request. So "delivery within 5 KM and takeaway" still gets "How do customers get their order?", because the question and its recommendation are fixed in components/data_patterns.json.
3. A delivery radius has nowhere to go. service_areas holds named places only (D-269). "Within 5 KM" fits nothing, so check_brief() reports it as "We may not have covered: delivery within radius of 5KM".
4. Things FORGE can do are marked "Not included".
   - "Make a menu item unavailable so it does not show" matched admin-dashboard-cms ("Admin screens are out of FORGE's scope"). But the menu table already has an Available switch, the owner edits it in Site data ("You manage these"), and the site already hides rows with it off (HIDDEN_FLAGS in backend/services/site_data.py). Nothing checks a request against the fields that already exist.
   - "A form where customers add reviews" matched user-generated-content and was dropped with an internal-sounding reason. The limit is real (visitors cannot publish straight onto the site), but the owner was never told plainly or given a choice.
5. Multiple branches was never decided. multiple-branches-locator in components/unsupported_capabilities.json still says "Confirm how the component handles this", and that note reached the owner. LocationMap.tsx shows one address only.
6. Suggestions ignore the request. grounding.propose_extras() picks extras by business type only. So a restaurant with two branches is offered "Location map" as an optional extra (it is needed), and social links are offered when the owner named no social account.
7. The summary second-guesses the owner ("We added WhatsApp chat. Remove it if you did not want it" right after they asked for it, H10), and the C question offers two features that mean the same to an owner ("Menu and catalog" vs "Product showcase grid", H12).
8. The notice time is never extracted. orders.prep_hours is ask: false, so the planner model guesses it (H18).

## The idea in one line

Extract everything the owner said into one business profile, gate every question against it, check every request against what FORGE can already do before saying "Not included", ask only what is still missing (max 4, as now), then show the owner what we heard.

Design rule: the model proposes (what the owner said, which field covers a request), with the owner's words as evidence; code checks the evidence and that the field or feature really exists, then writes the values. No case is hard-coded: the links between facts, features and fields live in the JSON catalogues.

## The rule every request must pass

Every request in the brief must end in exactly one of: Included (a feature, a field, or a locked choice); Asked (a question, only if the profile does not already answer it); Not possible, said in plain words with the closest thing we can do offered as a choice. "Not included" with an internal note, or a request that simply disappears, is a failed test.

## Day 1: Business profile (record only, no behaviour change)

A small list of facts, each with the owner's own words, where it came from, and how sure we are.

- agents/state.py: add BusinessFact (key, value, owner_words, source: said / answered / chosen_for_you, sure: yes/no) and profile: list[BusinessFact] on ClarificationState, ClarifiedBrief and BuildPlan (an exact copy, like theme; never written by a model). Add the class to msgpack_allowlist. Empty by default, so old paused runs still load.
- agents/clarification/schemas.py: IntakeOutput gets facts, each with evidence: business name, phone/WhatsApp, Instagram, the things they sell (names only), menu categories, notice time, how customers get orders ("takeaway" means pick up), delivery radius in km, number of branches, item options (size, flavour).
- agents/clarification/prompts.py: intake prompt v6.8 lists these keys and the recipe switches with their allowed values. Facts are taken before any question is planned.
- New agents/clarification/profile.py: keeps a fact only if its evidence is really in the request (same check as grounding.items_from_model) and the value is an allowed option or a plain number. Masked text stays masked.
- agents/clarification/brief.py: copy the profile into the brief. brief_view_for_model() keeps values out (the "no business details in prompts" rule stays).
- agents/planning/assemble.py: copy the profile into the plan.

Check: new tests/test_profile.py with two fixed (recorded) model outputs, no paid calls: the restaurant brief (R1 below) gives fulfilment=both, delivery_radius_km=5, branches=2, categories=yes; Ayesha's Cakes (the bakery case from earlier test runs: a cake seller who delivers, needs 48 hours notice, names items like chocolate cake) gives fulfilment=delivery, notice=48h, items=["chocolate cake", ...]; made-up evidence is dropped. test_brief.py, test_slots.py, test_clarification_flow.py, test_persistence.py still pass.

## Day 2 to Day 5 (for context only, do not build yet)

Day 2: gate questions with the profile (to_data_choices locks sure facts as the owner's answer, data_gap skips answered switches, interpret_answer adds facts from typed answers, delivery radius shown on site and order form, check_brief drops "may not have covered" when a fact covers it). Day 3: nothing silently dropped (requests covered by an existing field, review form question with two choices and a reviews pattern with a visible switch that starts off, multiple branches supported with one card per branch in LocationMap, suggestions follow the request). Day 4: honest summary, fewer generic questions, "What we heard from you" list. Day 5: simulated-owner test set (scripts/owner_requests.json), offline flow tests, live eval script (ask before running), docs.

## Owner test set (R1 for Day 1)

R1, the restaurant brief, exact text: "I want a website for my restaurant; I have two branches and I want to offer delivery within radius of 5KM and takeaway; I want to display my menu, business hours and a form for customers where they will add their reviews and we have to show our customers reviews that we got so far; also my menu is based on different categories with multiple items in each category; I want that for each menu item there should be an option to make it unavailable so then it will not appear on my site as long as its status is not available."

Not in this plan: no new database tables or migrations for FORGE itself; no checking of delivery distance against an address; no change to the question limit (stays 4) or the theme step; implementation details/ is not touched.
