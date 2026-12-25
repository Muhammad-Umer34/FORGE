# FORGE work log

What was done, when and why, newest first. One entry per piece of work. Each entry lists the decisions
it implements (see `decision-log.md`), the commits, how it was checked, and what was left open.
Dates are the commit dates in git.

---

## 2026-12-11 · Plan B phase 5, part two: the studio follows background steps (D-470)

- Built on Plan A PR 33 (merged into this branch; one conflict in `run_agent_turn`, both changes kept).
- Background start/confirm/plan change, reload-safe streams (Last-Event-ID), background "Update my site", asleep-preview notice.
- `npm test`: 16 tests in 6 files pass; build passes; lint 0 errors.
- Offline pytest with `site_template` packages installed: 1363 passed, 2 failed. Both come from `%-d` in
  `agents/frontend_generator/compiler.py:351`, which Windows' strftime rejects (Plan A file; reported to the friend).
- Not done: changing a built site by chat (not in PR 33). Not yet tried in the browser with a real model.

## 2026-12-11 · forge-next, Plan A Phase 4: speed and cost (D-404)
- Branch `feat/build-flex` from `forge-next` after PR 31. New `agents/models.json`, `backend/services/progress_log.py`, `tests/test_speed.py`. Changed: `agents/build_worker.py`, `agents/frontend_generator/gate.py` and `agent.py`, `agents/planning/nodes.py`, `prompts.py`, `schemas.py`, `graph.py`, shared `agents/state.py` (`PlanningState.prewritten_texts`), `agents/gateway.py`, `agents/preview.py`, `agents/database_generator/agent.py`, `gate.py`, `provision.py`, `agents/content_merge/injector.py`, `backend/routes/requests.py`, `backend/routes/business_details.py`, `backend/services/call_records.py`, `backend/core/config.py` (FORGE_ASYNC_STEPS, off), `scripts/openrouter_prices.py`.
- Checked: new tests in test_speed.py, test_gateway.py, test_build_flex.py, test_preview_share.py, test_db_provision.py; build times measured on the salon site (14.7 s full, 3.2 s type check only, 1.2 s with cache). Full suite with a local PostgreSQL: 1653 passed, the same 28 container-only failures.
- Also (Plan B's request): looser phrases in `components/unsupported_capabilities.json` for card payments, automatic WhatsApp/SMS, Google reviews, customer logins, live chat, Instagram posts and automatic emails.
- Left: paid runs to measure the contract 7 budgets on the 9-request set; per-part type check; gate reusing the preview folder; FORGE_ASYNC_STEPS stays off until Plan B's studio follows the background steps.

## 2026-12-11 · forge-next, Plan A Phase 3: custom parts and custom data (D-403)
- Branch `feat/build-flex` from `forge-next` after PR 30. New `site_template/lib/site-data.ts`, `site_template/lib/locale.ts`, `agents/site_locale.py`, `components/list_columns.json`. Changed: shared `agents/state.py` (CustomComponentSpec reads/sends_to/calls/own_form, BuildPlan left_out_details and locale), planning (schemas, prompts, assemble.custom_data, checks 6 and 9b, data_patterns optional_fields and one_line, nodes), frontend (custom_writer data brief, code_scan + scan_code.mjs data rule, compiler own forms, left-out details, locale, no_sample items), integration I9, site_lists, database compile (overnight hours) and agent (time zone), site_data free times, DataForm, CartPanel, cart.ts, MenuCatalogGrid (sizes), data_patterns.json (working_hours rule removed), component_needs builder.
- Checked: `tests/test_custom_data.py` (20), overnight hours on a real PostgreSQL, type check and `next build` of a data part, a menu with sizes and a UK site. Full suite with a local PostgreSQL: 1632 passed; the 28 failures are the same as on forge-next (container only).
- Left: step 8 (compiler special cases into component_needs.json) not started; paid runs of requests 1, 2, 3, 4, 9, 11; Plan B to fill `brief.locale` and send the new spec fields' words from the chat.
## 2026-12-11 · Plan B phase 5, part one: frontend tests, question card gone (D-468, D-469)

- Removed the question card and its types/API call; STATE_VERSION 4. Fixed the last lint error (replay effect).
- Vitest + Testing Library set up; 10 tests in 4 files pass. `npm run build`, lint (0 errors, 1 old warning) and tsc pass.
- Offline pytest: 1221 passed, 28 failed (the same 28 as forge-next 5a526bb), 247 skipped.
- Waiting on Plan A Phase 4 for the rest of phase 5: async confirm/approve with reload-safe streams, evicted-preview wake, change-by-chat box.

## 2026-12-11 · Plan B phase 4: fewer and smaller requests (D-465–467)

- Rebased feat/chat-studio onto forge-next 5a526bb (Plan A phases 1 and 2); no conflicts.
- Reply shares a step (gateway opt-in, toolbox guard), fixed cacheable chat prompt with the draft on the latest message, one-line library, code promise check (model check off by default), template acceptance tests.
- New tests/test_chat_cost.py (6). Offline suite: 1221 passed, 28 failed, 247 skipped; the same 28 fail on forge-next 5a526bb.
- Not measured with a real model yet: no key on this machine. Run `python scripts/measure_chat.py` to fill docs/eval-runs/.
- Phrase gaps in Plan A's capability file seen in tests: "pay by card", "send WhatsApp messages automatically", "pull reviews from Google" match no phrase.

## 2026-12-10 · forge-next, Plan A Phase 2: build flexibility (D-402)
- Branch `feat/build-flex` from `forge-next` after PR 29. Planner: `checks.py` (impossible-only check 5, library feature gone custom needs a rationale, Home without hero, check 2b), `prompts.py`, `schemas.py` (`no_hero_reason`), `assemble.py`, `fixed.py`. Retrieval: `ranker.py`. Build: `gateway.py` (Haiku first for custom parts), `gate.py` (patch fixes, own errors only, bisect for unnamed errors, tiers), `custom_writer.py` (3 files per part, cache key, `cached`/`keep_in_cache`, `variant_shell`), `variant_writer.py` and `agent.py` (cache), `file_store.py` + `backend/services/generated_files.py` + `backend/db/tables.py` + migration 0014 (`part_cache`), `build_worker.py` (`typecheck_only`), `compiler.py` + `site_template/lib/site-lists.ts` (per-item pages).
- Checked: new `tests/test_build_flex.py` (patch fixes, own errors only, tiers, bisect, part size, cache key and folder move, a repeated request writes no part, countdown not refused, custom with rationale, Home without hero, Home with only a banner, item pages); updated planning, gate, gateway, retrieval and code-scan tests. Full suite 1477 passed, 171 skipped. A salon site with `app/services/[slug]/page.tsx` passed type check and `next build`.
- Left: migration 0014 on Supabase (asked), paid runs of acceptance requests 5, 6, 8, 10; Plan B to make `wish.custom_capability` and `grounding._phrase_capability` impossible-only.

## 2026-12-10 · forge-next, Plan A Phase 1: model-written code made safe (D-401)
- Branch `feat/build-flex` from `forge-next`. New `agents/frontend_generator/code_scan.py` and `scan_code.mjs` (the scan), `gate.py` (stage S: one safety fix round, then the fallback; every fix scanned), `postprocess.py` ("use client" on every model file; import problems left to the scan), `custom_writer.py` (prompt names the rules and `safeEmbed`; `accept` no longer uses the I9 regex), `compiler.py` (browser-only wrapper per model part), `agent.py` (issues kept, only scanned parts reach the preview, `safety_rounds` in the report), `site_template/lib/utils.ts` (`safeEmbed`, `EMBED_PREFIXES`), `site_template/lib/forge.ts` (browser guard), comments in `preview.py` and `build_worker.py`.
- Checked: new `tests/test_code_scan.py` (44 hostile snippets refused, 10 normal parts pass, the embed list matches the template, `import fs` ends as the fallback after one fix round with a clear line, an unsafe later fix is thrown away, no Node = no model code); `tests/test_custom_writer.py` builds a site whose part throws when loaded (a direct import breaks `next build`, the wrapper builds); updated gate, postprocess, patcher, integration-check tests. Full offline suite 1459 passed.
- Left: custom parts still have no data (Phase 3 adds `@/lib/site-data` to the allow-list); no paid run.

---
## 2026-12-11 · Plan B phase 3, finished: dead code out, defaults as suggestions (D-463, D-464)

- Removed the fixed-question code that D-458 had only unhooked (prompts, slot questions, apply_defaults, wish talks, reference guesser, intake schemas) and the tests that drove it.
- Baseline defaults are now tick-box suggestions once the owner asked for parts; refusal lines say why, the nearest thing and that the rest is built; custom parts can be removed; draft notes stripped from reasons.
- Closed KI-08, KI-10, KI-13, SL-12, SL-14.
- Offline suite: 1202 passed, 23 failed (the same 23 build-side failures as forge-next), 184 skipped. tests/test_chat_phase3.py: 51 tests.

## 2026-12-11 · Plan B phase 3: one chat path, driven by context (D-458–462)

- Removed the fixed-question path from the clarification graph and nodes; the chat agent is the only way in. Deleted the 61 tests that drove that path (test_clarification_flow, test_wish_conversations, and one each in the profile, chat graph and chat API tests).
- Readiness check instead of blocking slots; free facts with labels; locale saved by `save_business` and copied to the brief; custom parts keep page, visitor action and needs-data; refusals only for `impossible` capabilities.
- New `tests/test_chat_phase3.py` (46 tests). Offline suite: 1308 passed, 23 failed, 183 skipped. The same 23 fail on forge-next without these changes (frontend compiler, gate, patcher, postprocess, variant writer: build side).
- Not done in this phase: bakery/salon examples inside the old prompt blocks, baselines as suggestions (grounding.py), KI-10. Phrase gap for Plan A's capability file: "send WhatsApp messages automatically" and "pull reviews from Google" match no phrase.

## 2026-12-10 · forge-next, Plan A Phase 0: the contract commit (D-400)
- Branch `forge-next` from main 8c207a5. Exactly section 6 of `FORGE-SHARED-CONTRACT.md` plus the 12-request set (`scripts/unusual_requests.json`).
- `agents/state.py` (locale, feature page/data/visitor action, fact label, any page name, `theme_source`, larger limits, `STATE_VERSION` 3), `backend/core/config.py` (four flags on by default), `tests/conftest.py` (preview, build gate, database off in tests), `components/unsupported_capabilities.json` (`kind` on all 30), `agents/catalogue.py` (`impossible_capabilities`, `custom_ok_capabilities`, kind checked on load), new `agents/orchestrator/progress.py`, `backend/models/requests.py` + `backend/services/requests.py` + `backend/routes/requests.py` (`planning`, `built`), new migration `0013_planning_built_statuses.py`, `frontend/src/types/request.ts` (`ProgressEvent`, statuses), small studio changes so `built`/`planning` show like `planned`/`processing` (`ForgeStudio.tsx`, `OutcomeView.tsx`, `RequestHistory.tsx`), `.gitattributes`, deleted vector search files.
- Tests fixed for the new defaults: `test_chat_agent_graph.py` (40 messages), `test_plan_models.py` (version 3), `test_slots.py` (limit 8), `test_planning.py` (one-change test sets its own limit of 1). New `tests/test_forge_next_contract.py` (12 tests).
- Checked: offline suite (see the commit); `tsc` in `frontend/` shows only the two older Next-generated type errors.
- Left: migration 0013 must be applied (`alembic upgrade head`) before a build finishes on a real database, or saving status `built` breaks the check constraint (needs Muhammad's OK for the real Supabase). The async endpoints (contract 6.5) come in Plan A Phase 4.

---
## 2026-12-11 · Plan B phase 2: setup that works first time (D-457)
- Branch `feat/chat-studio`. New `.env.example`; root `README.md` rewritten (it was one line); `frontend/README.md` and `docs/friends-note.md` updated to the new steps.
- Checked: every name in `.env.example` was taken from a grep of `os.getenv`/`os.environ`, `gateway.py`'s per-task names and `process.env`. Not checked: a fresh clone set up from the README on another machine.
- Left: `backend/README.md` still names the `FORGE-1` folder and Gemini as the default; it belongs to the build side (Plan A).

## 2026-12-11 · Plan B phase 1: studio fixes (D-450 – D-456)
- Branch `feat/chat-studio` (from `main`). `frontend/src`: new `components/clarification/steps.ts` and `StageProgress.tsx`; `ForgeStudio.tsx`, `StudioHeader.tsx`, `RequestHistory.tsx`, `BuildPanel.tsx`, `ChatThread.tsx`, `PlanReview.tsx`, `ConfirmationPanel.tsx`, `OutcomeView.tsx`, `RequestComposer.tsx`, `projects/SiteData.tsx`, `services/requests.ts`, `types/request.ts`; focus rings in 13 files; the five unused SVGs in `public/` removed.
- Checked: `npm run build` passes; `eslint` shows only the older error in the build replay effect (also on `main`); `tsc` only the two missing Next-generated types. Not checked in a browser against a running backend.
- Left: the `complete` outcome screen stays, because `backend/routes/requests.py:126` still sends that status. Real progress events and the `planning`/`built` statuses need the backend side (Plan A).

## 2026-12-09 · Visitor pages owned by the planner, phases 0 and 1 (D-334)
- Branch `planner-owns-visitor-pages` (from `recipe-page-types`), uncommitted. `agents/frontend_generator/compiler.py` (writes `lib/routes.json`), `agents/integration/checks.py` (I13), `agents/backend_generator/gate.py` (two-visitor probe), `agents/planning/schemas.py` (`SectionOut.visitor_call`), `assemble.py` (planner-placed call sections, fallback page, `_take_off`), `checks.py` (one section per call), `prompts.py` (rule), `nodes.py` (calls shown to the planner).
- Checked: `tests/test_visitor_calls.py` 23 passed with a local PostgreSQL; full suite 1427 passed, the same 29 container failures as the base commit.
- Left: a real-model planning run to see the planner use `visitor_call`; storing the planner's raw answer.

## 2026-12-08 · FORGE chatbot, Day 7: the chat screen (D-317)
- Branch `forge-chatbot`, uncommitted. `frontend/src/types/request.ts` (`ChatData`), `services/requests.ts` (`sendMessage`), new `components/clarification/ChatThread.tsx`, `ForgeStudio.tsx` (chat branch, `chatTurn`, no dimming for a chat turn).
- Checked: `eslint` (only the older error in the build replay effect), `tsc` (only the two missing Next-generated types), and a browser render of `ChatThread` on a temporary page (removed): thread, quick replies, working line, sent message, counter. Not run against the real backend.

## 2026-12-08 · FORGE chatbot, Day 6: the backend (D-316)
- Branch `forge-chatbot`, still uncommitted. Plan `plans/forge-chatbot-plan.md` Day 6. No model call, no database in the tests.
- `backend/core/config.py`: `FORGE_CHAT_AGENT` (env, default off) turns the chat on for new requests: `_run_config()` sets `Limits(chat_agent=...)` and records the `clarification_chat` model. Requests already running keep the setting they started with (it is in their saved run config).
- `backend/routes/requests.py`: a `chat` pause is shown as status `needs_clarification` with `data.type == "chat"` (no new status, so no migration); new `POST .../{id}/message` (`{"text": ...}`: typed text or the text of a quick reply; refuses blank text with 422 and a run that is not waiting in a chat with 409; takes `durability="exit"` like an answer); a change typed on the summary (`/confirmation` with `edit`) goes back into the chat and returns the next chat turn. `_run` now streams with `subgraphs=True`, so the "Checking: ..." and "Saved: ..." lines the agent's tools write inside the clarification subgraph reach `GET .../events`; the lines of each chat turn start from an empty list.
- `agents/clarification/tools.py`: `Toolbox.notify` and `_note`: look-ups give "Checking: <need>", saved changes give their "Saved: ..." text, refusals and `view_draft` give nothing. `nodes.py`: `_progress_writer`.
- Resume after a restart needed no change: the chat waits at an interrupt like any other screen, so `GET` and `/resume` read it from the saved run.
- Checked: `tests/test_chat_api.py` (6 tests: through the real graph and a saved checkpoint: first turn, message, wrong endpoint, blank text, summary not a chat turn, restart with a new graph on the same checkpoint, change on the summary, progress lines, switch off, run config). Full suite 1177 passed, the same 23 `node_modules` failures. The database-backed API tests are skipped here (no `TEST_DATABASE_URL`).
- Left: the screen (Day 7); the real database path of the new route (status recording is the same call every route uses, but it was replaced in these tests).

---

## 2026-12-08 · FORGE chatbot, Day 5: the agent node and graph (D-315)
- Branch `forge-chatbot`, still uncommitted. Plan `plans/forge-chatbot-plan.md` Day 5. No paid run: the model is scripted in the tests.
- Switch `Limits.chat_agent` (default False, so nothing changes until Muhammad turns it on), `max_chat_steps` 8, `max_chat_messages` 20, `max_promise_checks` 2. `ChatTurn.quick_replies`, `ClarificationState.promise_checks`.
- `agents/clarification/nodes.py`: `agent_turn` (one turn: the agent reads the chat and the draft, calls tools through `Toolbox`; works on a copy, so a failed turn changes nothing; ends by asking the owner, opening the summary, ending the chat or failing on the budget) and `await_owner` (interrupt only: payload `type: "chat"` with the messages, buttons and messages left; the owner's text is sanitised and a harmful one is refused as in intake). Promise check (`_promise_check`): one small model call reads the chat, the draft and the cannot list; findings of the first two checks go back to the agent through `show_summary`, later ones become "Please check" notes on the summary. At the message limit no model call is made: the summary opens with an assumption and `slots.apply_defaults` fills gaps, or the run fails plainly if nothing about the site is known.
- `agents/clarification/graph.py`: after `sanitise_input` the switch picks `agent_turn` or the old `intake`; `agent_turn` -> `await_owner` -> `agent_turn`; a finished summary goes to `build_confirmation`; a change typed on the summary is another chat message (`apply_confirmation`, chat branch) and returns to `agent_turn`. `check_brief` skips the old model review in chat mode (the promise check replaces it); the confirmation payload's `edits_left` and `actions` follow the chat limit.
- `prompts.py`: `CHAT_SYSTEM` (instructions, `chat` v1.0) with the capability sheet, the fact keys and the draft as it stands; `PROMISE_SYSTEM` (`promise` v1.0). The instructions name no business type and none of the test prompts.
- Checked: `tests/test_chat_agent_graph.py` (17 tests, through the real orchestrator graph with the checkpoint serializer: pause and resume, summary, confirm into planning, refused tool, promise check, change after the summary, limits, harmful text, model failure pauses and continues, switch off). Full suite 1171 passed, the same 23 `node_modules` failures.
- Left: the backend does not know the `chat` pause yet (Day 6), the screen (Day 7), no real model has run the instructions (Day 8).

---

## 2026-12-08 · FORGE chatbot, Day 4: status steps built into the dashboard (D-314)
- Branch `forge-chatbot`, still uncommitted. Plan `plans/forge-chatbot-plan.md` Day 4. No model call.
- `components/data_patterns.json`: the orders recipe has two `status` fields and two `status_flow` rules chosen by the fulfilment switch: delivery and both (New, Confirmed, Preparing, Out for delivery, Delivered, Cancelled) and pick-up (New, Confirmed, Ready for pickup, Collected, Cancelled).
- `agents/planning/data_patterns.py`: `build(design, locked, status_steps)` and new `apply_status_steps(entities, steps_by_table, renames)`: the owner's steps replace the status choice's options and default, the flow rule moves one step forward and keeps Cancelled reachable, the rule is locked; wrong steps are a plan problem, a table the site lacks is skipped. `agents/planning/assemble.py` passes `brief.status_steps`.
- `components/forge_capabilities.json` (the sheet) and the chat tools' `feature_details` now say the steps are built, and show both default step sets. KI-70's first point is closed; new KI-73 for what is still not possible (skip or go back a step, change steps on a built site, no customer page).
- Checked: `tests/test_status_steps.py` (11 tests: both variants, one flow rule, compile to SQL, owner steps, Cancelled with and without, renamed table, skipped table, wrong steps, public status kept, `build`), one more tool test; the whole suite is run again at the end of the day.
- Left: no browser check of the dashboard on a built site (Day 8); old sites unchanged.

---

## 2026-12-08 · FORGE chatbot, Day 3: the tools (D-313)
- Branch `forge-chatbot`, still uncommitted. Plan `plans/forge-chatbot-plan.md` Day 3. No model call: the tools are plain code.
- New `agents/clarification/tools.py`: `Toolbox(c, cat, limits, request_text)` gives 22 tools (`specs()` for the gateway, `run(name, args)` as its `run_tool`). Look-ups: `find_features`, `feature_details`, `check_limit`, `view_draft`. Changes: `set_business`, `set_style`, `set_language`, `add_feature`, `remove_feature`, `adapt_feature`, `add_custom_part`, `record_fact`, `set_visitor_details`, `set_service_areas`, `no_visitor_actions`, `set_data_choice`, `set_status_steps`, `note_not_included`, `note_assumption`. Conversation: `ask_owner`, `show_summary`, `end_not_a_website`.
- Every change needs `owner_words` found in the owner's messages (the first request plus the owner's chat turns, `grounding.evidence_found`). Ids come from the catalogue, the recipes and the theme lists. `add_feature`, `adapt_feature` and `add_custom_part` refuse what a "cannot" entry covers (phrases and name parts, W-26) unless the feature is that entry's own alternative. Limits: custom parts `max_custom_features`, adapted parts `max_variant_sections`, 8 assumptions, status steps 2 to 8.
- Look-ups score the catalogue and the sheet by shared words, rarer words counting more (no word list, no business named). `set_status_steps` starts at the recipe's first status, keeps "Cancelled" when the recipe has it, and refuses step names the owner never used unless `proposed` is set (then an assumption shows on the summary). `show_summary` needs the purpose and the visitor-action slot, runs `draft_brief` and `code_checks`, and has a hook for Day 5's promise check. `end_not_a_website` only when nothing about the site is saved.
- Each call logs one line on logger `forge.tool` (`tool <name> [saved|refused]: input -> answer`), via `fallback_log.tool_logged`.
- Checked: 35 new tests in `tests/test_chat_tools.py` (accepted and refused for every tool, and a run through `run_agent_turn` with the scripted model). Full suite 1142 passed, 154 skipped, the same 23 `node_modules` failures as before.
- Left: the node and graph (Day 5), the promise check, the chat endpoint, the screen. `Toolbox` is built fresh each turn from the saved draft; nothing in it needs to survive a restart.

---

## 2026-12-08 · FORGE chatbot, Day 2: the agent loop in the gateway (D-312)
- Branch `forge-chatbot` (Day 1 still uncommitted underneath; not committed). Plan `plans/forge-chatbot-plan.md` Day 2. No paid run yet.
- `agents/gateway.py`: `run_agent_turn(task, system, messages, tools, run_tool, max_steps, budget_usd)` runs one turn of a chat with tools: the model answers or calls tools, code validates each call's arguments with the tool's Pydantic model, runs the tool, returns its answer, and repeats until a tool ends the turn (`ToolResult.ends_turn`), the model answers in plain text, the step limit (8 by default) or the budget stops it. Unknown tools, wrong arguments and a tool that raises go back to the model as the tool's answer; a ModelCallError (provider failure, or a tool that called a model) is not swallowed and carries `.usage`. Two provider paths: LangChain `bind_tools` (OpenRouter, Vertex, AI Studio) and the Claude API's native tool use (`tool_choice` auto; the provider's own reply is kept in `AgentMessage.raw` and sent back untouched, so Claude's thinking blocks survive). Same transient retries and fallback model as the other calls; one `CallRecord` per attempt (task `clarification_chat`, agent `clarification`); a stop by budget is recorded as `budget_blocked`. A reply cut off by the output limit is asked again briefly.
- New task `clarification_chat`: Sonnet 5.5 on OpenRouter (fallback Opus 5.5) and on Claude, effort low; the old `clarification` calls keep Luna. Overridable with `OPENROUTER_CLARIFICATION_CHAT_MODEL` and the like.
- `_langchain_once` usage filling moved into `_fill_langchain_record`, shared with the agent path (no behaviour change).
- `scripts/check_agent_tools.py`: the tiny paid check for Muhammad (saves a fact, then asks the owner; prints PASS or FAIL, tokens and cost).
- Tests: `tests/test_agent_turn.py` (18, new) with `tests/agent_fakes.py` (a scripted model that stands in for one provider attempt, so the loop, retries, records and budget run for real). Full run: 1107 passed, 154 skipped, the same 23 site-template failures as before.
- Paid check (Muhammad's PC, OpenRouter, Sonnet 5.5, 2026-12-08): PASS. One step: three `save_fact` calls with the owner's exact words, then `ask_owner`; 692 in / 426 out tokens, $0.0056. Only one step was used, so the tool-result round trip is still unseen with a real model.
- Left: the Claude path is tested against a fake client only. KI-71.

---

## 2026-12-08 · FORGE chatbot, Day 1: one honest list of what FORGE can and cannot do (D-311)
- Branch `forge-chatbot` (from `conversational-fit` ce981f6; not committed). Plan `plans/forge-chatbot-plan.md` Day 1 (clarification agent only, seven days). No paid run.
- Why: the restaurant test marked "status updates from a dashboard" as not included (the phrase "manage orders in a dashboard" sat under "admin panel") and "order tracking" as not available (one entry mixed stock counts, live delivery, a customer status page and "track my order"). Owners get no admin panel, but they do change the status of orders and bookings in the FORGE dashboard.
- Done. `components/forge_capabilities.json`: what FORGE gives every site (the dashboard with statuses, the owner's own lists, no admin panel, a small special part) and what it can only half do (delivery time promise, delivery radius, customers seeing their order status, owner told at once). `agents/catalogue.py` loads it (`provided`, `halfway`, `capability_sheet()`, `sheet_hash` in the catalogue version). `unsupported_capabilities.json`: `admin-dashboard-cms` loses "manage orders in a dashboard" and "back office" and now says where the owner manages things; `inventory-delivery-tracking` keeps stock counts and live delivery location; new `customer-order-status-page` ("track my order", "order status page") with the dashboard-plus-WhatsApp offer.
- Prompts: `fit_blocks` now sends the sheet (provided, halfway, unsupported) to intake, wish and edit calls; intake v6.17, wish v1.3, edit v6.4. A request for exactly what FORGE gives (`covered_by` an id of the sheet that covers requests) is resolved "covered" and shown as "Already part of your site", never a special feature (`grounding.covered_by_forge`, `brief.covered_requests(c, cat)`).
- Tests: `tests/test_capability_sheet.py` (19, new): sheet loads and shares no id with the cannot list, plain words, prompts carry the sheet, "manage orders in a dashboard" and similar phrases for pharmacy, bookings and so on match no cannot entry, real "cannot" requests still match, covered for several business types, information-only ids never covered. Full run: 1089 passed, 154 skipped; the same 23 failures as before the change, all in site-template tests that need `node_modules` (not installed in this cloud container).
- Left: the status steps are still a fixed set per record type (orders: New, Confirmed, Ready, Done, Cancelled); the sheet says so plainly. Day 2 on.

---

## 2026-12-07 · Conversational fit: why paid runs P1-P5 took three paths, and the fixes (D-310)
- Branch `conversational-fit` (on 96da543; committed locally, not pushed). No paid key: the causes were found from the code and checked with fake model outputs.
- Causes. (1) `IntakeItem.fit_decision` defaulted to "fits", the schema sent to the model showed `default: "fits"`, and the rule called fits "the usual case"; so a skipped or quick judgement was silent "fits". (2) `wish.from_intake` returns nothing for "fits", so `ground_items` ran the old branches: "fits" plus `alternative_feature_id` (services price list / menu and catalog) became `ambiguous`, i.e. the old fixed kind C question "You wrote ... Which of these did you mean?" (P1, P2); "fits" with one id added the menu silently (P3); only an explicit ask reached the talk (P4). The intake prompt even offered two ways to say "unclear" (the alternative id and ask_what_you_mean) and code only listened to one. (3) No log line is written on the "fits" path, so the runs had no `forge.fallback` line at all. (4) The review (`BriefReview`) never saw what was left out, and `profile.covered` excluded left-out items, so a "Left out" wish came back as "We may not have covered"; it also had no idea that the salon's location sentence is not a request, or that a typed answer had been applied. (5) The goal is the intake's sentence, written before the wish was settled, and nothing rewrites it.
- Fixes. `schemas.IntakeItem.fit_decision`: default None in Python, required with no default in the JSON schema the model gets (OpenAI strict and the JSON-mode prompt). `RequestedItem.fit_missing`. `wish.needs_judgement` (no judgement for a catalogue-matched item, or "fits"/none with two different features equally likely), `wish.from_decision`, `wish.unjudged`, `wish.suggested`. `nodes.ground_items` -> `_judge_wishes`: such a wish gets one first look by the wish call (`WISH_SYSTEM`, empty talk), so the question is the model's own; no call left or broken output -> ask (never "fits"), logged. `grounding.ground_items`: with the wish talk on, a two-way wish never becomes `ambiguous` (safety net: talk with the logged fallback question). Logs: `fallback decided [wish_fit]` when the judgement is missing, two-way, or could not be had; `model decided [wish_fit]` for every judgement the model gave (new `fallback_log.model_decided`). Review: `brief_view_for_model` has "LEFT OUT"; `profile.covered(..., told=True)` (wish talk on) also counts settled wishes, the owner's checked business words and location, and answers whose question is settled; `BriefReview.goal` replaces the goal (plain, at most 200 characters) when the run had a wish talk; a talk that asks sets risk flag `wish_talk` so the review runs. Prompts: intake v6.16 (fit judgement required for every item, an alternative id means ask, the goal leaves an asked wish out, "usual case" removed), edit v6.3 (same rule), wish v1.2 (first look; visitors must say where when the owner goes to them or delivers), review v6.3 (LEFT OUT counts as covered, business words and applied answers are not requests, goal).
- Tests: `tests/test_wish_conversations.py` 106 -> 122 (+16 D-310: schema required, prompts, P1/P2 two-way fits asked in the model's words then mapped, P3 missing judgement looked at again, missing then fits, missing with broken output, missing with no call left, wish talk off unchanged (kind C and silent add as before), grounding safety net, model judgement logged, P4 left-out told once with a real miss still shown, goal rewritten, applied answer not missed, unsafe goal kept, review filter unchanged with the talk off, LEFT OUT in the review view). Old fakes that predate the field now say `fit_decision="fits"`; tests of the old kind C question run with `Limits(wish_talk=False)`; R12 (team or FAQ) is asked through the first look. Whole suite: 1104 passed, 143 skipped, 0 failed (was 1088).
- Left: the model can still answer "fits" for a salon menu with one id; code cannot catch that without word lists (by design), so P3 depends on the new prompt wording (paid run). The first look is one extra wish call per unclear wish (cost unmeasured). KI-69.

---

## 2026-12-06 · Conversational fit, Day 4: the fit rule on the summary and plan screens, honest custom parts (D-309)
- Branch `conversational-fit` (Days 1-3 still uncommitted underneath; not committed). Plan `plans/conversational-fit-plan.md` Day 4, steps 4.1-4.4, plus the cheap KI-67 fixes. No paid run.
- (4.1) `EditInterpretation.add_items` are `IntakeItem`s (fit and build fields) and it gets `visitor_details`; still on the strict path. `prompts._FIT_RULE` is the intake's fit and build rule, used by `INTAKE_SYSTEM` and `EDIT_SYSTEM` (edit v6.2); `edit_user` gets the three `fit_blocks`. `nodes.apply_confirmation` passes the catalogue to `items_from_model`, so an unusual wish added on the summary opens a kind M talk through `ground_items` (only while `Limits.wish_talk` is on). (4.2) Planning `FIX_SYSTEM`: a plan change that does not fit the business is not added and is said in `unsure`; `fix_user` gets a BUSINESS block for change requests; `PlanPatch.unsure` merged into the site's `unsure` (shown on the plan screen). (4.4) `SITE_SYSTEM` rule for `adapt_note`; `assemble.unplanned_changes` notes an agreed change the plan left out. W-26: `wish.custom_capability` (capability phrases + `checks.forbidden_capability`, the nameParts rule `_forbidden` now uses) turns a custom part that needs payment or login into Not possible, logged `[custom_capability]`; intake v6.15 / wish v1.1: the agreed description says only what it does. W-28: `state.PartOutcome`, `AgentArtifacts.parts`, `frontend_generator.agent.part_outcomes` (writer failures and gate fallbacks, plain reasons); `build_outcome` adds `parts` when there are some; `PlanReview` lists "Parts made for your site". KI-67: a left-out wish's assumption is not repeated in the screen's list; the re-ask `context` holds only FORGE's last question, the card says "Thanks for your answer."
- (4.3) Tests: `tests/test_wish_conversations.py` 65 -> 106: edit prompt and blocks, W-19 through the real edit call (accept, and "You decide" told once), W-19 with `wish_talk` off, a plain edit item, no echo of a rude reply, W-26 (payment, "log in", "account"; `cannot_promise` not read), 4.2 prompt and patch `unsure`, 4.4 prompt and plan note, W-28 (`part_outcomes` with a fake gate: dropped, spending limit, not written, failed site, code-drawn form; `build_outcome`; checkpoint serialisation), the owner set R1-R12 twice: with fit fields "fits" and the wish talk on (all clean, no talk), and each with one unclear extra wish talked about over a typed reply and dropped (every expected line still there, the wish told once as Left out). Changed: Day 2 schema test (edit now has fit fields), versions, W-09/W-10 context. Whole suite: 1047 passed, 143 skipped before; now 1088 passed, 143 skipped, 0 failed. `npx tsc --noEmit`: only the known LayoutProps / PageProps errors; eslint clean on the three changed frontend files.
- Paid runs for Muhammad: `plans/conversational-fit-paid-runs.md` (P1-P12).
- Left: paid runs (Day 5); a payment or login custom wish worded outside the catalogue's phrases relies on the model (KI-68).

---

## 2026-12-06 · Conversational fit, Day 3: a typed reply about a wish is read by the model (D-308)
- Branch `conversational-fit` (Days 1-2 still uncommitted underneath; not committed). Plan `plans/conversational-fit-plan.md` Day 3, steps 3.1-3.6. No paid run.
- (3.1) `schemas.WishTurnDecision` (decision, ids, evidence, question, reason, `owner_explained`, `understood`, `changed_mind`, build fields, visitor details, areas, facts; stays on the strict path). `prompts.WISH_SYSTEM` (wish v1.0) and `wish_user(...)` (the three `fit_blocks`, the first request, the wish, the numbered talk, follow-ups used). `nodes.interpret_answer`: a typed reply to an open kind M talk calls the wish call instead of the answer call (`_wish_turn`); broken output twice is a "not understood" turn, never a failed run. (3.2) `wish.apply_turn`: an accept whose own `owner_explained` is false becomes ask; the Day 2 `check` (ids, quotes in the owner's turns, accept only from a reply, build fields); ask -> `ask_again` (never the same question twice: the model's question, else two fixed fallbacks, logged `[wish_question]`), else settle; `talk.explained` when the model says explained and a quote is in a reply; `changed_mind` kept only when found in a reply (with what was said before it); reply facts that could add a feature are held like the wish's own. `wish.run_out` ("ran out" rule, also used when no question is left): explained and the wish names a library feature -> added as asked, else left out and told. (3.3) `AnswerInterpretation.visitor_details`, `service_areas` (answer v6.3), saved with the same trimming. (3.4/3.6) `brief.heard_lines`: "Left out" (dropped or left out, with the way back), "Added as you asked" (reason, "Not usual for a <business>"), "Your choice" with the reason for a typed mapping, "Built specially for you" (agreed name and description, the made-new line, each `cannot_promise`), "changed for you: <change>" for adapt, "You first said X, then Y; we went with Y."; "Areas you serve:"; `code_checks` names open talks. (3.5) `Question.note` / `context`, `question_payload` adds them only when set. `state.py`: `WishTurn.note`, `WishTalk.first_said`, `WishTalk.explained`, `HeardLine.status` three new values. Frontend: `QuestionData.context`/`note`, `HeardStatus` type; `QuestionCard` shows "We asked / You said" and the note in place of the generic re-ask line.
- Tests: `tests/test_wish_conversations.py` 43 -> 65: prompt rules and talk rendering, strict schema, W-01, W-02, the Day 2 limit ("I serve tea to waiting clients" understood, not asked again), W-03 (never the same question twice), W-04 typed (booking, home address, "Areas you serve"), W-05, W-08, W-09, W-10, W-11, ran-out with and without an explanation, no question left, W-20, W-19 (edit-time item with a judgement; the edit call itself is Day 4.1), 3.3 on kind B, W-27, adapt line, open talk check. Two Day 2 tests changed: the typed-answer test now uses the wish call (it is W-01), W-03 uses scripted wish decisions. First run of the new W-08 showed an "accept" on "do it" passing the checks, so an accept now also needs the model's own `owner_explained`. Whole suite: 1026 passed, 143 skipped before; now 1047 passed, 143 skipped, 0 failed. `npx tsc --noEmit`: only the known LayoutProps / PageProps errors; eslint clean on the two changed files.
- Left for Day 4: edit-time fit (`EditInterpretation` fit fields, `EDIT_SYSTEM`), planner rule for `adapt_note`, W-26 (custom needing payment or login refused), build result per custom part (W-28), owner set R1-R12 offline.

---

## 2026-12-06 · Conversational fit, Day 2: the first message can open a talk about a wish (D-307)
- Branch `conversational-fit` (Day 1 still uncommitted underneath; not committed). Plan `plans/conversational-fit-plan.md` Day 2, steps 2.1-2.4. No paid run.
- (2.1) `schemas.py`: `RequestItem` (base, used by answers and edits) and `IntakeItem(RequestItem)` with the fit and build fields; intake prompt v6.14 with one fit rule. (2.2) New `agents/clarification/wish.py` (`from_intake`, `check`, `build_problem`, `question_text`, `start`, `settle`, `answer_by_button`, `leave_out`, `close_spent`, `hold_facts`, `release_facts`). `state.py`: `WishFit`, `RequestedItem.fit`, resolutions `talk` and `left_out`, `WishTalk.held_facts`, question kind `M`, `BriefFeature.adapt_note`. `grounding.items_from_model(..., cat)` stores the checked judgement (intake only); `ground_items(c, cat, limits)` calls `wish.start` first. (2.3) `slots.py`: kind M gap, question, button answer, "You decide", defaults; `select_next` closes talks whose 2 follow-ups are used. `nodes.py`: counts follow-ups, keeps a typed answer in the talk. `brief.py`: open talks block the check; agreed custom name/description/limitation; `adapt_note`. `profile.covered` ignores open and left-out wishes. (2.4) build applied by `wish.settle`. Frontend: `QuestionData.kind` gets "M"; `QuestionCard` uses a smaller title for kind M.
- Tests: `tests/test_wish_conversations.py` +29 (fields and rule, today's path without fit fields, salon menu, W-03, W-04 with the held delivery fact, W-06, W-07, W-12..W-18, W-22..W-25, not_possible, spare parts shop, typed answer kept in the talk, "Leave it out"). Day 1's W-21 now expects the injected open talk to be asked (kind M). `test_profile.py` prompt version v6.14. A first try put the fit fields on the shared item: `test_gateway` showed the answer schema leaving the strict path, so the fields moved to `IntakeItem` only. Whole suite: 997 passed, 143 skipped before; now 1026 passed, 143 skipped, 0 failed. `npx tsc --noEmit`: only the known LayoutProps / PageProps errors; eslint clean on the two changed files.
- Left for Day 3: `WISH_SYSTEM` and `wish.apply_turn` for typed answers, the "owner explained" rule, heard-line statuses, `context` / `note`, `AnswerInterpretation.visitor_details`/`service_areas`.

---

## 2026-12-06 · Conversational fit, Day 1: the model sees the business and what each feature does (D-306)
- Branch `conversational-fit` (from main f8123c3; not committed). Plan `plans/conversational-fit-plan.md` Day 1, steps 1.1-1.4 (with the "Changes 2026-12-06 evening": no business-kind list, no tags). No behaviour change for existing flows; no paid run.
- (1.1) `agents/catalogue.py`: `feature_details()` (id, name, components' `description`, example phrases); `unsupported_summary()` adds `Why not: <reason>`. `prompts.fit_blocks(c, cat)` renders the business block, feature details and unsupported list; `intake_user` takes an optional `business` block; intake uses `fit_blocks` (prompt v6.13, rules for `business_words` and `core_feature_id`). (1.2) `IntakeOutput.business_words`, `core_feature_id`, `core_evidence`; `grounding.business_from_model` checks them; `nodes.intake` stores them on `ClarificationState`. (1.3) `grounding._core_feature` uses the checked core id when the baseline offers it, else the old label match, logged `fallback decided [core_feature]`. (1.4) `state.py`: `WishTurn`, `WishTalk`, `ClarificationState.wish_talks`, `Limits.max_wish_followups`, `Limits.wish_talk`.
- Tests: new `tests/test_wish_conversations.py` (15: prompt blocks, no business types in the prompt, reasons, checked quotes and core id, W-02b both ways, W-21 pause and resume with a `WishTalk`, strict serialisation). `test_profile.py` prompt version v6.12 -> v6.13. Whole suite: 982 passed, 143 skipped before; after steps 1.1-1.4 982 passed (old tests), then 997 passed, 143 skipped, 0 failed with the new file.
- Left for Day 2: `IntakeItem` fit fields, `wish.py` checks, kind "M" question, `WISH_SYSTEM`; the answer and edit calls still get `feature_summary()`.

---

## 2026-12-06 · Hard-coded patches, group 3: model first, old check as a logged fallback (D-305)
- Branch `hard-code-group-3` (not committed; carries the uncommitted group 2 work). Plan `plans/hard-coded-fixes-plan.md` steps 11-18. No paid model key: every step proven offline with fake model answers for both paths.
- New `agents/fallback_log.py`: `fallback_decided(item, ...)` and `differs(item, ...)`, warning lines on logger `forge.fallback`. (12) `unsupported_capabilities.json`: `nameParts` on online-payments and user-accounts-login; `Capability.name_parts`; `checks._forbidden` reads them, `_FORBIDDEN` deleted. (13) `grounding.py` logs when `_phrase_capability` or `_restates_purpose` decided and when the model's id and the phrases differ; intake prompt v6.12: a payment app in any words is still that capability. (16) `IntakeFact` gets `name`, `number`, `day`, `opens`, `closes`, `closed`; `profile._from_parts` builds the same `Haircut=1500` / `Monday=11:00-20:00` value, checked as before; the string is the fallback. (18) `IntakeOutput.reference_link`; `reference_style.link_from_model` keeps it when it is in the user's words; `nodes.reference_url` falls back to `find_url`. `owner_rows.py` sets the `hides_row` fields (names only for plans before D-304). (11) `TextOut` / `TextSlot` get `action_word` and `flagged`; the writer prompt asks for both; `texts._starts_with_action` and `_flagged_by_writer`; `nodes._apply_texts`, `_keep_unchanged_texts` and `assemble._text_slots` carry them.
- Skipped with reasons in D-305: policy regexes, greeting lists, `_ACTION_PHRASES`, `_NOT_PLURAL`, `DETAIL_WORDS`.
- Tests: 11 new in `tests/test_hard_coded_fixes.py` (31 in all); `test_profile.py` prompt version v6.11 -> v6.12. Whole suite: 974 (step 12), 978 (13, 16, 18), 982 (owner rows and 11) passed, 143 skipped, 0 failed (972 before). Paid runs to prove each item: `plans/group-3-paid-runs.md`.

---

## 2026-12-06 · Hard-coded patches, group 2: marks and screen hints instead of guesses (D-304)
- Branch `hard-code-group-2` (not committed). Plan `plans/hard-coded-fixes-plan.md` steps 7-10.
- (7) `form_handler.form_view` sends `network_names` (from `components/social_networks.json`) with the social field; `BusinessDetails.tsx` uses them and its own `NETWORK_NAMES` copy is gone (`services/businessDetails.ts` type). (8) Review notes (`clarification/nodes.py`) and the notice-time line (`brief.py`) no longer say "Change something"; the notice line carries `HeardLine.fixed_by_change`; `ConfirmationPanel.tsx` adds the hint under "Please check" and under that line only while the button is there. `brief._without_change_asks` and its regex deleted. (9) `brief.theme_preview`: the theme cards show the owner's business name (profile fact, else "Your business") and the chosen visitor action's label (else "Contact us"); `ThemePicker.tsx` `PREVIEW_WORDS` trade regex deleted (`slots.VISITOR_ACTION_LABELS` made public). (10) `DataField.hides_row`; `data_patterns.json` marks `available`, `visible`, `open`; `data_patterns.finish` keeps the old names as the mark for fields the model or owner adds; the stored table contract (`compile._contract`) carries `hides_row`; `site_data.hiding_columns` reads the mark, and tables stored before D-304 (no mark on any column) by the old names. Personal fields: every recipe field the name guess catches was already marked `personal` in the recipe, and stored tables already carry `personal`; a test now holds that.
- Tests: 6 new in `tests/test_hard_coded_fixes.py` (20 in all); `test_clarification_flow.py` B5 test and two `test_profile_day4.py` tests changed to the new note wording. Whole suite after each step: 967, 967, 968, 972 passed, 143 skipped, 0 failed (966 before). With a local Postgres (`TEST_DATABASE_URL`) the site-data tests pass, including the hidden catalogue item. Studio `npx tsc --noEmit`: only the two old `LayoutProps` / `PageProps` errors (Next.js generated types missing); lint only the old `ForgeStudio.tsx` error. No paid run; screens not checked in a browser.

---

## 2026-12-06 · Hard-coded patches, group 1: catalogue data instead of lists in code (D-303)
- Audit extended (`plans/hard-coded-fixes-audit.md`, section D, items 11-20) and plan written (`plans/hard-coded-fixes-plan.md`). Built only the six steps that tests prove offline.
- (1) `component_needs.json` (via `build_component_needs.py` OVERRIDES): Testimonials `items` carries `shows_reviews`; `site_lists.py` reads it (`REVIEW_SECTIONS`, `REVIEW_COLUMN_FOR` removed), `assemble.ensure_review_form` finds the section by it. (2) `planning/checks.py`: login/payment words match whole name parts (`_forbidden`), so "authors" is no longer a login. (3) `components_catalog.json`: order form `impliedBy` fulfilment / delivery radius (no `atLeast` = any value); `grounding.implied` replaces `ORDER_FACTS` and the two `"order-request"` special cases. (4) `acceptance.form_features()` reads the `onSubmit` rule instead of a list of five ids. (5) New `components/social_networks.json`; `form_handler.py` loads hosts, profile links and names from it. (6) `compiler.py`: when no page id says booking, order or contact, the main button goes to the first inner page holding a form.
- Tests: new `tests/test_hard_coded_fixes.py` (14). Whole suite after every step; final 966 passed, 143 skipped, 0 failed (952 before). No paid run, no browser.

---

## 2026-12-06 · Friend test fixes, Day 5: polish (D-302)
- Library: `Hero.tsx` (no demo badge), `Navbar.tsx` (logo to home), `Footer.tsx` (dead links out), `DataForm.tsx` (typed values kept), `site_template/next.config.ts` and `frontend/next.config.ts` (`devIndicators: false`).
- Studio: `BuildPanel.tsx` four plain steps with the log under "Technical details", download label; `ForgeStudio.tsx` sticky progress bar, owner links only after a build.
- Tests: new `tests/test_site_polish.py` (3). Whole suite 949 passed before it, 143 skipped, 0 failed. Studio lint: only the old `set-state-in-effect` error. No paid run, no browser.

---

## 2026-12-06 · Friend test fixes, Day 4: the confirm screen (D-301)
- `agents/clarification/nodes.py`: `await_confirmation` keeps theme, ticked extras and removed defaults on "edit"; `interpret_answer` resolves a "which did you mean" item from the typed words. `brief.py`: `_without_change_asks`. B7 fixed at the cause: `schemas.py` wording for `service_areas` (delivery only) and a `location` fact (intake prompt v6.11), no code guard. `ConfirmationPanel.tsx` sends the picked look and extras with a change.
- Tests (4 new in `tests/test_clarification_flow.py`): the theme and the typed answer were each shown to fail without the fix. Whole suite after `npm ci` in `site_template`: 949 passed, 143 skipped, 0 failed (the Day 1 to 3 failures were only the missing site build tools, so the new site form change also builds). Studio lint on `ConfirmationPanel.tsx` clean. No paid run, no browser.

---

## 2026-12-06 · Friend test fixes, Day 3: the plan matches the request (D-300)
- `components/data_patterns.json`: recipe `admissions`; `applications` links optional. `agents/planning/data_patterns.py`: `hold_form_fields`, `hold_areas` merges a twin field; `assemble.py` calls it with the owner's `form_field` facts; profile key `form_field`; intake prompt line.
- `agents/backend_generator/agent.py` + `site_template/components/DataForm.tsx`: `showWhen` (address only for delivery). `form_handler.py` and `owner_words.py`: plain Business details labels.
- Tests: new `tests/test_admissions_form.py` (7). Suite 910 passed, the same 23 environment failures. `site_template` type check: no error in `DataForm.tsx`. No paid run, no browser.

---

## 2026-12-06 · Friend test fixes, Day 2: the owner's facts reach the site (D-299)
- `agents/clarification/profile.py`: keys `staff`, `item_price`, `item_minutes`, `open_hours` with code checks; intake prompt v6.10.
- New `agents/database_generator/owner_rows.py`: rows from facts by recipe; `integrate` adds them (empty lists only). First build gets typed hours and name (`_stated_details`); details form opens with typed hours and the project's name; planning keeps a stated business name (`assemble.use_stated_name`).
- `site_template/components/DataForm.tsx`: visitor wording for empty lists.
- Tests: new `tests/test_owner_rows.py` (8: facts kept or dropped, salon rows, no length no service, bakery rows, no doubling, name, hours, first build). Suite: 902 passed, the same 23 environment failures as Day 1. No paid run, no database run (rows are tested with a fake site-data layer).

---

## 2026-12-06 · Friend test fixes, Day 1: honest builds (D-298)
- `agents/database_generator/seed.py`: sample dates start after the longest notice rule (A1). New `tests/test_seed_notice.py` (0 to 720 hours).
- `backend/routes/requests.py`: `build_outcome()` reads the saved run; the plan envelope carries `build`; `POST .../retry-build` (A2, A3). Test in `tests/test_orchestrator_parallel.py`: build fails, reason is plain, a retry ends done.
- Studio: red "could not be finished" card with Try again, Build (failed) in the step bar, no preview for a failed build. `components/Footer.tsx`: newsletter only when a handler stores the address (A6).
- Checks: new tests pass; whole suite 893 passed, 23 failed only for lack of node and the site's build tools on the cloud machine (4 of them fail the same way without this change). Studio eslint: one old error in `ForgeStudio.tsx` (set state in an effect); type check shows the 2 old missing-type errors from `next typegen`. Not tried in a browser, no paid run.

---

## 2026-12-06 · Agent plumbing, Day 4: the review form and the switch on (D-297)
- `assemble.ensure_review_form` adds the form section (code-built `DataForm`) next to Testimonials; no model writes it, and the frontend skips writing custom parts that code draws. Hidden bot field in `DataForm` plus a drop in `app/api/data/[table]/route.ts`; consent and thank-you wording for reviews; the review form is not counted as a custom part.
- `visitor-reviews` is `available: true`: the whole road works offline: question, fact, recipe, check 33, form, bound Testimonials.
- Tests: compile (form placed, route made, thank-you text, no model part), the route test on the local database (a visitor cannot publish, hidden until Shown, email never returned, flood refused), site type check and production build with the review form.
- Paid calls: none (nothing for a model to write). Day 5 (one paid restaurant run) was skipped at Muhammad's request (2026-12-06) and remains open: a real model choosing the reviews recipe is unproven live.

## 2026-12-06 · Agent plumbing, Day 3: the review question behind a switch (D-296)
- Catalogue: new capability `visitor-reviews` with its question and `"available": false`; `user-generated-content` keeps forum/comments/photos. `Capability.held_ask` keeps the held question.
- Clarification: the approval answer records the fact `visitor_reviews = approve`. Planning: the reviews recipe is offered first, call 2 runs for it, check 33.
- Tests: switch off (honest wording, no question), switch on (question, answer, fact, heard line, you-decide), forum and comments in both states, check 33 and call 2 (`tests/test_profile_day3.py`, `tests/test_data_checks.py`).
- Left: Day 4 builds the review form (a custom part) and flips the switch. No paid call, no commit.

## 2026-12-06 · Agent plumbing, Day 2: Testimonials shows the approved reviews (D-295)
- `site_lists.py`: a second list kind (the reviews table) bound to Testimonials with its own column map; Testimonials never takes a price list; the typed list stays as the fallback. `site_template/lib/site-lists.ts`: number columns arrive as numbers (stars). Integration I3/I5 and the backend gate know shown-review tables.
- Tests: compile test (page reads `reviews`, column map, price list unchanged) and the case with no reviews table (`tests/test_frontend_compiler.py`).
- Left: the review form (a custom part that sends name, rating, comment; Day 4), clarification question (Day 3). No paid call, no commit.

## 2026-12-06 · Agent plumbing, Day 1: visitor reviews in the data layer (D-294)
- Plan `plans/agent-plumbing-plan.md` (five days), reviewed by Opus 5.5; every change accepted (status instead of a visible switch, an allow-list of public columns, no new role, no hook, check numbers from 32).
- Built: recipe `reviews`; `DataEntity.public_status/public_columns` into the contract; `list_public` for approved reviews only (status exact, no samples, allow-listed columns, newest 20); own write allowance and a cap of 200 waiting reviews; plan check 32.
- Tests: recipe expansion, contract, check 32 (3 cases), and on the local database: hidden until shown, email never returned, a visitor cannot set the status or use other fields, the waiting cap.
- Left: Day 2 (Testimonials bound to the rows, owner words), Day 3 (clarification question), Day 4 (custom part gets rows as a prop), Day 5 (one paid run). No paid call, no commit.

## 2026-12-06 · Clarification live fix round 1 (D-293)
- The first studio run of the restaurant request (OpenRouter, $0.115) showed: a review choice the plan could not build, "Please check" notes that contradicted the list, an invented contact form, internal names on the plan screen, three questions where none were needed, the hide-an-item wish not recognised, and small wording slips. Each is fixed offline and recorded in D-293.
- Tests: the restaurant request now asks nothing, shows the hide wish as already covered, has no "Please check" note, one delivery line and no contact form (`test_the_restaurant_request_is_summed_up_without_contradictions`); `tests/test_owner_words.py` (labels, columns, lead-time lock). Older tests changed to the new behaviour; the review question of kind R is kept and tested with a made-up choice.
- Left alone on purpose: the reviews table, the Instagram social-links suggestion, the theme wording.

## 2026-12-06 · Clarification quality, Day 5: a test set that measures the owner's experience (D-292)
- `scripts/owner_requests.json`: 12 owner messages (restaurant, cake shop, salon, dental clinic, maths tutor, caterer, a Roman Urdu bakery, gym, florist, photographer, a shop with same-kind lists, a clinic with team and FAQ). Each lists the recorded reading of the message, the lines "What we heard from you" must show with their mark, and the questions that must not be asked. Only R1 was in the plan; R2 (from the tests) and R3-R12 were written for this set.
- `scripts/clarification_metrics.py` measures three numbers per request: redundant questions (want 0), requests accounted for (want all 53 expected lines), internal notes shown to the owner (want 0). `tests/test_clarification_flow.py` runs all 12 offline with recorded model answers: 12 requests, 53/53 lines, 0 redundant, 0 internal notes.
- `scripts/run_clarification_eval.py` runs the same set with the real model. Run once on 2026-12-06 after the owner said so (OpenRouter as in .env; no Claude key is set): 12 requests, 50 s, redundant 1, accounted 48/53, internal notes 0, 7 of 12 clean. The live check accepts a line when its mark matches and half its words are present. The code does not record the cost for this graph ($0.000 shown).
- The summary shows the owner's chosen words for a choice (the label of the picked option) and "How customers get their order" for an answered fulfilment fact.
- The flaky plan-screen test is fixed in the test: the fake graph keeps every input and the test waits until the approval reached the run. 10 runs out of 10 passed.
- Docs: H10 and H12 marked fixed, H18 root-fixed (the notice time is a fact the owner's words lock), KI-58, problem-journal 52.
- Left: the live run; the review question always says "reviews", even when the wish was a forum or comments.

## 2026-12-06 · Clarification quality, Day 4: an honest summary (D-291)
- "What we heard from you": the confirmation screen lists one line per request and per shaping fact (branches, delivery radius, how orders reach customers, notice time), each marked Included, Your choice or Not possible, with what it became (`brief.heard`, `heard_lines`, `ConfirmationPanel.tsx`). The restaurant request gives 9 lines. A notice time the recipe cannot hold is said as Not possible, not lost.
- Fewer generic questions: two features that show the same kind of list (same items, photos and prices) are not asked about; the first is used and noted under "Choices we made for you" (the old "We assumed" heading). When a choice is asked, the question quotes the owner's own words.
- "We added X" is dropped when a request item or a stated fact is behind X.
- Flaky `test_the_plan_screen_is_approved_or_changed_through_its_own_route`: not order-dependent. Alone it failed 1 run in 5: its fake graph records the last input per thread, and the first run's background task can finish after the approve call, so `inputs[rid]` is the first run's dict, not the resume command. A timing race in the test's fake. Not changed.
- Checked: `tests/test_profile_day4.py` 8 passed; `npx tsc --noEmit` and eslint clean. Whole suite: 998 passed, 8 skipped, 2 failed: the plan-screen test above (race) and test_slots stated-defaults, which used the menu and product-grid pair that is now one kind; I changed it to team and faq and it passes. The 2 internet-only tests are left out.

## 2026-12-06 · Clarification quality, Day 3: nothing silently dropped (D-290)
- Branches: `LocationMap` takes `branches` (name, address, city, phone, hours): two or more give one card each with a directions link (no embedded map); one or none keeps the single address and map. The business details form asks for the list (optional). Two or more branches said for sure make the Location map a stated feature (`implied_by` on the feature in the catalogue); `multiple-branches-locator` is replaced by `nearest-branch-finder` (only "find the nearest branch" is unsupported).
- A request an existing field already does: the model may set `covered_by` ("listings.visible"); code accepts it only if it is a yes/no field of a data recipe that serves a feature on the site. The request becomes "covered", is said in plain words on the summary ("Already covered"), and plan check 31 needs the field in the plan. Fixes the wrong "admin panel" match for hiding an unavailable item.
- Review form: the "user-generated-content" wish is now one question with two plain choices (customers send me a review through a form and I choose which to show (recommended); only reviews I add myself). Both keep the testimonials; the first also keeps the contact form (reviews arrive as messages in Site data). Same default under "You decide" and when questions run out (with an assumption note).
- Suggestions: `needs_fact` (social links need an Instagram or WhatsApp fact) and `implied_by`; a suggestion made from a fact says so in its reason.
- Notes in owner words: reasons of 9 capabilities no longer name the library or ask to "confirm"; a test fails on component ids or developer notes in owner-facing text. The model sees up to 8 phrases per capability (was 4).
- Checked: `tests/test_profile_day3.py` 18 passed; `npx tsc --noEmit` and eslint clean on the changed frontend files; frontend compile and typecheck tests 154 passed. Whole suite: 991 passed, 8 skipped, 1 failed (test_project_requests plan-screen route: its fake graph hands back a dict; it fails the same with my changes stashed, and it passed in the Day 2 run, so it depends on test order), the 2 internet-only tests left out.
- Left: Testimonials reading approved reviews from a Site data table (a reviews recipe whose visible switch starts off, and a second kind of site list); reasons for suggestions made only from the business type still say "often useful for a <business>".

## 2026-12-06 · Clarification quality, Day 2: the profile answers questions (D-289)
- A fact the owner stated for sure now settles a recipe switch (`"fact"` on the switch in `data_patterns.json`: fulfilment, notice_hours, item_options, menu_categories). `profile.locked_choices` feeds `data_gap` (not asked again) and `draft_brief` (locked as the owner's answer; a real answer still wins).
- A half-sure fact: the question is still asked, with the owner's words as the recommended option (`profile.switch_hint`).
- Choosing an option adds an "answered" fact; a typed answer adds facts through `AnswerInterpretation.facts` (answer prompt v6.2), checked like intake facts (`profile.merge`: a later answer replaces an older single-value fact).
- Delivery radius: in the brief text ("Delivers within 5 km of the business."), on the order form's address label, and as an assumption that says FORGE does not check distances. Not checked anywhere.
- `check_brief` drops "We may not have covered" when every word is in the owner's words for a fact the plan uses (`profile.covered`).
- Checked: `tests/test_profile_gate.py` 12 passed. Whole suite: 974 passed, 8 skipped (the 2 internet-only tests in test_integration_live.py left out, as they fail on a DNS lookup here).
- Open: `to_data_choices` of the plan is `brief.data_choices` here (no function of that name); a notice time with no matching recipe option (3 days) is not locked (KI-56).

## 2026-12-06 · Clarification quality, Day 1: the business profile (D-288)
- Branch `clarification-requests-fixes` (from main d8f6e4a). Record only: nothing asks, plans or builds differently.
- `BusinessFact` (key, value, owner_words, source, sure) and `profile` on ClarificationState, ClarifiedBrief and BuildPlan (default empty; old paused runs load). `msgpack_allowlist` picks the class up by itself.
- Intake prompt v6.8 lists the fact keys (choice options read from the recipes); `IntakeOutput.facts`; new `agents/clarification/profile.py` keeps a fact only if its words are in the request and the value is allowed.
- The brief and plan copy the profile; `brief_view_for_model` and the planner's brief view leave it out.
- Checked: `tests/test_profile.py` 10 passed (restaurant R1, bakery case, made-up facts dropped); test_brief, test_slots, test_clarification_flow, test_persistence 54 passed, 5 skipped. Full suite: 962 passed, 8 skipped, 2 failed (both in test_integration_live.py, which needs the internet: DNS lookup fails here; they fail the same without my changes).
- Open: the facts are not used yet (Day 2).

## 2026-12-05 · Customising a library component, Day 4 (D-287)
- Plan screen: "Adjusted for you" fold listing each customised part and its change (`adjusted_parts` in the plan summary, `PlanReview.tsx`, type in `request.ts`; the frontend type check passes).
- Business details form: a customised section's extra props are asked as optional fields (`content_schema.needs_of`); the compiler uses the owner's answer, else the plan's sample.
- Known issues for what is out of scope: KI-55 updated.

## 2026-12-05 · Customising a library component, Day 3 (D-286)
- Whole suite before Day 3: 952 passed, 8 skipped, 0 failed.
- Paid run of the 8-request set (`tests/_live_trials.py all`): 7 right first time, the 8th (testimonial stars) after one retry; $0.1276 in total; all eight patched components built together. Diffs and results in the report; results file `tests/_live_results.json`.
- Fixed on the way: the icon check swapped real alias icons (CheckCircle2, HelpCircle) for Sparkles, in customised copies and custom parts (problem 51).
- Planner-level run (`tests/_live_planner.py`, approved 2026-12-05): a restaurant brief with a sale countdown went through the real planner; it marked `home.call-to-action` (cta-banner) with 2 extra props; the patch took 2 calls ($0.0417; first was too big); build OK. The planner's own cost was not captured. The recorded countdown patch was rendered in a headless browser on the dark band layout (`tests/_render_countdown.py`, `tests/_shot.py`): readable, ticking.

## 2026-12-05 · Customising a library component, Day 2 (D-285)
- Planner: `customise` in the site-design schema, prompt bullet, plan checks (length, count, names).
- Gateway: task `frontend_variant` (Sonnet 5.5) and `call_text`; `agents/frontend_generator/variant_writer.py` writes patch blocks, up to 3 tries with the refusal reason fed back.
- Gate: a variant's fix round is patch-style; 2 rounds, then the library part returns. Agent run customises up to 3 sections one after another inside the $1 cap.
- Tests: fake-model suite in `tests/test_variant_writer.py`, four unplanned requests (dark-mode switch, sold-out ribbon, sale countdown, per-product WhatsApp) built together in a real type check and build. No paid model call made.
- Live trials (Muhammad approved, 2026-12-05, `tests/_live_trials.py`, writer only, planner not run): menu sizes $0.0141, sold-out ribbon $0.0113, sale countdown $0.0212, total $0.0465; each took 1 call, 0 fix rounds, no fallback; the three together passed a real type check and build. The model also removed imports it no longer used (and in the countdown swapped one icon), which the checks allowed.

## 2026-12-05 · Customising a library component, Day 1 (D-284)

**Why** Muhammad: when a customer needs only a slight change to a component we have (a size picker on the menu), an agent should edit a copy of it instead of FORGE ignoring the wish or writing a whole custom part. Plan: `plans/component-customisation-plan.md` (reviewed by Opus 5.5).

**What**
- `agents/state.py`: `ExtraProp`, `Customise`, `PlannedComponent.customise`, `Limits.max_variant_sections = 3`; plan check 19 counts customised sections and refuses one that is custom or showcase.
- `agents/frontend_generator/patcher.py` (new): parse and apply SEARCH/REPLACE and INSERT_AFTER blocks all-or-nothing on LF text; guards; `prepare` renames the export and adds the extra props.
- `custom_writer.py`: `variant_part(section, reply)` builds a `Part` of kind `variant` (2 fix rounds, keeps the library file's own imports). `gate.py` reads `Part.max_rounds` and says "the standard part" when it drops a variant. `postprocess.py` takes the extra allowed imports.
- `compiler.py`: a variant still goes through `_listed()` (owner rows, categories, cart key) and gets its extra props.

**Checked** `tests/test_patcher.py` (29), plus new tests in the compiler, gate and planning tests, and a real type check and production build of the menu with a hand-written patch. No model call, no cost.

**Left open** (Day 2) the model-facing schema field and planner prompt, the writer prompt, a patch-style fix prompt (today's fix prompt asks for whole files), the `frontend_variant` gateway task, live runs for real costs.

## 2026-12-05 · Cart-style ordering (D-283)

**Why** Muhammad: a site where visitors place orders gave a plain form; visitors should keep adding items while they scroll the menu, see the running order and total, then check out.

**What** `site_template/lib/cart.ts` (the cart, kept in the browser under one key per site), `site_template/components/CartPanel.tsx` (side panel on wide screens, bottom bar on phones, hidden on the order page), `components/MenuCatalogGrid.tsx` (Add button, then a quantity stepper), `site_template/components/DataForm.tsx` (the order form shows the cart lines, quantities and total, and sends them as the same `items`), `agents/frontend_generator/compiler.py` (the cart exists only when the site has an order form and a menu list in Site data). No table or column change, no migration. Tests: `test_frontend_compiler.py`, `test_frontend_typecheck.py`, `test_site_data.py`.

**Left open** Not looked at in a browser. Only the menu grid component has the Add button; other list components keep the old order form.

---

## 2026-12-05 · Friend-test fixes, Day 5: a new site starts with empty lists (D-282)

**Why** The owner did not want the made-up rows ("Sample name 1") in every table.

**What** The sample rows still exist while the site is built, because the database, backend and integration checks need rows to choose from; when the build ends `agents/orchestrator/graph.py` (`_drop_samples`) removes them with the existing `site_data.clear_samples`, so a new site opens with empty lists. Forms: `site_template/components/DataForm.tsx` says "Nothing to choose from yet. The site owner adds these on the Site data page." instead of staying on "Loading…"; `site_template/lib/site-lists.ts` keeps the page's own sample menu while the table is empty; the Site data page says "Nothing here yet. Add your first ...". Existing sites and databases are not touched. Test: `test_owner_data.py`.

**Left open** A site built before this change keeps its sample rows (the owner's "clear samples" button still works).

---

## 2026-12-05 · Friend-test fixes, Day 4: the brand colour, the site's font and the theme card (D-280, D-281)

**Why** Friend test (TOT restaurant): the built primary (#904a41) was a toned version of the logo colour, the site's font was never used, every theme card stayed clickable after a logo was given, and the logo was missing from the first build.

**What** `agents/theming.py` (`exact_primary`: the given colour is the primary, moved only as far as contrast needs; `google_font`; `_extracted` facts on the source theme), `agents/reference_style.py` (website Google fonts by name), `agents/clarification/brief.py` (card carries `extracted`), `agents/orchestrator/graph.py`, `agents/frontend_generator/agent.py`, `backend/services/generated_files.py` (the kept logo reaches the first build), `frontend/src/components/clarification/ThemePicker.tsx` (one main card with colours, font, corners, mode; the two suggestions greyed behind "Use our suggestions instead"), `ConfirmationPanel.tsx` (a new set of themes beats an older pick), `types/request.ts`. Tests: `test_theming.py`, `test_content_apply.py`.

**Left open** Fonts outside the fixed Google list still use the nearest pair. Not checked visually in a browser.

---

## 2026-12-05 · Friend-test fixes, Day 3: where is my menu? (D-279)

**Why** A friend test (TOT restaurant): the owner could not find where to enter menu items. By design (D-268) the menu is kept in Site data and the form did not say so.

**What** `backend/routes/business_details.py` (the details answer also gives `site_lists`: table, label, row count, quick-add columns; and `site_data_names`),
`frontend/src/services/businessDetails.ts`, `frontend/src/components/projects/BusinessDetails.tsx` (a "Your menu" card: count, link to Site data, quick add
through the owner-data endpoint, items just added; the sentence now names what is in Site data). No database change, no new storage.
Tests: `test_business_details_api.py`.

**Left open** Photos stay on Site data. Days 4 and 5 of the plan.

---

## 2026-12-05 · Friend-test fixes, Day 2: opening hours (D-278)

**Why** Plan problem 4: 5 pm to 2 am was refused and the per-day form was slow.

**What** `agents/content_merge/form_handler.py` (later closing = next day; equal times refused), `agents/frontend_generator/compiler.py`
(`displayHours` "(next day)"), `components/BusinessHours.tsx` (Open Now across midnight), `frontend/src/components/projects/BusinessDetails.tsx`
(new `Hours` widget: one pair of times, "Every day", "Mon to Fri", "Sat and Sun", per-day changes). Stored shape unchanged, no database change.
Tests: `test_content_form.py`, `test_content_apply.py`.

**Left open** Booking hours across midnight (KI-48). Days 3 to 5 of the plan.

---

## 2026-12-05 · Friend-test fixes, Day 1: separate previews and no made-up social icons (D-276, D-277)

**Why** A friend test (TOT restaurant): the studio showed another friend's site, and the built site had social icons nobody gave.
Plan: `friend-feedback-fixes-plan.md` (problems 5 and 6).

**What**
- `agents/preview.py`: several previews at once (one per request, at most 3, oldest used stopped); each on a free port; with
  `.forge_share.json` `{"preview_tunnels": true}` each gets its own `cloudflared` tunnel. `scripts/share.py` tunnels the studio only.
- `compiler.py`, `components/Footer.tsx`, `components/SocialLinksBar.tsx`: no sample social links; the footer takes `socials`.
- Tests: `tests/test_preview_share.py` (rewritten), `tests/test_frontend_compiler.py` (two new).

**Checked** Not yet run on the PC (this work was written from a cloud session without the project's Python packages).
**Left open** Restart the backend and `share.py` to use the new preview code; Days 2 to 5 of the plan.

---

## 2026-12-05 · FORGE shared with friends through a tunnel (D-274)

**Why** Muhammad: friends should try FORGE and report flaws, from this PC, for the cost of at most a few builds.

**What**
- Read-only check first: one public address works (the studio forwards `/api`; the backend is local only); no secrets
  reach the browser; the old limit (20 builds per user per day) could have spent the whole $5 key.
- Sign-up needs `INVITE_CODE` (`backend/routes/auth.py`, `RegisterBody.invite_code`, a field on the sign-up form).
- New builds are refused once `llm_calls` costs reach `FORGE_SPEND_CAP_USD` (`call_records.total_cost`,
  `routes/requests.py`). `.env`: 1 build per user per day, 12 per day, 15 sign-ups per day, cap $3.50.
- `cloudflared` installed with winget; `scripts/share.py` started; `FRONTEND_URL` set to the tunnel address; backend
  restarted. `docs/friends-note.md` written for the testers.

**Checked** The public address serves the sign-up page; a wrong invite code is refused (403); the cost query works.
**Left open** A real friend run through the tunnel; the cap at its limit; KI-46. Nothing committed yet.

---

## 2026-12-05 · Cost of every model call in the database, and OpenRouter as the provider (D-272, D-273)

**Why** Muhammad: track cost, model, provider and tokens for every run, finished or cancelled, tied to its project,
with totals. The Claude and Vertex keys stopped working, so calls go through OpenRouter. Plan:
`plans/cost-tracking-plan.md` (approved, days 1-5).

**What**
- Day 1, OpenRouter (D-272): `LLM_PROVIDER=openrouter`; GPT-6 Luna for clarification, Sonnet 5.5 for planning, plan
  fixes, custom parts and build fixes, each with its own fallback and reasoning effort; overridable in `.env`.
  Cost of each reply is OpenRouter's reported charge; `PRICES` holds OpenRouter's prices as the fallback.
  `scripts/openrouter_prices.py` compares the table with openrouter.ai. `langchain-openai==1.7.0` back in
  requirements; `.env` got `LLM_PROVIDER=openrouter`.
- Day 2, records (D-273): a `CallRecord` for every attempt (retries, fallbacks, invalid output, errors, refusals,
  calls blocked by the cap), handed to the run's recorder (`gateway.recording()`); the step name comes from
  LangGraph. A failed call's spending travels on its error (`usage_of`), so steps add it to the run total.
  Parallel custom-part calls now carry the run's context.
- Day 3, database: migration 0012 (`llm_calls`, views `run_costs`, `project_costs`, `user_costs`; no foreign keys;
  hidden from the REST API); `backend/services/call_records.py` writes each row in the background.
- Day 4, wiring: every graph step run by the API records its calls; Cancel and greetings keep their rows;
  `GET /api/projects/{id}/costs` (owner only; a deleted project's cost stays visible to its owner).

**Checked** Gateway tests 51 (OpenRouter client, settings and key spellings; real charge vs estimate with cache;
a record per attempt with retries, fallback, invalid output, refusal, budget block; a broken recorder; parallel
calls; step names through `invoke` and `astream`). `tests/test_call_records.py` (4) and 2 new API tests on a real
PostgreSQL: rows written from worker threads, cancelled and forgotten runs keep their cost, project and user totals,
owner-only access, a deleted project keeps its cost. Migration 0012 down and up. Full suite: no new failures (the
cloud copy lacks the build toolchain and mail settings for 32 older tests, which fail the same way without these
changes). On Muhammad's computer after Day 1: 860 passed, 0 failed; the price check matches OpenRouter.

**Open** The code is in the cloud copy and must be copied to `D:\FYP\FORGE-1` (folder access was blocked).
Migration 0012 is approved for Supabase and not applied yet. The first real OpenRouter calls (a small file call and
booking-01) wait for Muhammad's "run the paid calls". KI-45 (a paused call is not in the run's own total). Not
committed.

---

## 2026-11-30 · Pictures and files in Supabase Storage, days 1-3 (D-270)

**What**
- Buckets `site-images` (public), `visitor-uploads`, `site-downloads` (private) created on Supabase with size and
  type limits (with Umar's OK, as part of the approved plan).
- `backend/services/storage.py` (Supabase REST with the service key; an in-memory stand-in for tests),
  `backend/services/images.py` (decode and save again, no EXIF, WebP 400/800/1600, logo icons, share card).
- Migration 0011: `site_assets.url`, `path`, `bytes` optional. `scripts/move_images_to_storage.py` moves older pictures.
- Business details and Site data pictures are stored as links; files removed with their picture, row or project.
- The theme logo becomes the site logo; favicon and home-screen icon; a share card on "Update my site";
  "Main picture" and owner-word labels ("Photo" for avatarUrl); several gallery photos at once, moved up and down.
- Visitors attach a photo to a form ("Photo" field type, `POST /api/site-data/visitor-files`, site route
  `app/api/visitor-files`); the owner opens it through a 10-minute link ("View photo" in Site data).
- "Download my website": a zip in private storage, one-hour link, from the "site is ready" panel.
- A home-page thumbnail after each build, shown on the projects list.

**Checked** `tests/test_images.py` (16: location removed, three widths, never enlarged, fake pictures refused, icons,
share card, layout icons and card, visitor photos private and only this site's, the download, thumbnails local
only), plus the business details, content apply and owner data tests (updated for links). Studio type check and
lint clean.

**Live** (2026-12-01, keys in `.env`, migration 0011 applied with Umar's OK, no older pictures to move): Storage
upload, public read, signed link and delete; a logo and a main picture uploaded in the studio (previews from the
400 px width); "Update my site" put the logo icons (32, 180 px), the share card (1200x630, brand colour, logo, name,
headline) and the pictures' Storage links into the site; the download zip (5 pages, 91 files) through a signed link,
its public link refused; a thumbnail captured (1280x800) and stored.

**Social links (D-271)** "+ Add a link..." with one box per added network; names and handles become links; never
required. `tests/test_content_form.py` +13 cases.

**Open** A visitor photo needs a "Photo" field on a form (tested by API only). A deleted public picture stays in the
CDN cache for a while (unique links, so harmless). The Supabase session pooler hit its 15-client limit once while the
backend ran (KI-35).

---

## 2026-11-30 · Round 4 fixes, day 3: delivery areas and typed field changes (H6, D-269)

**What**
- `service_areas` from the intake and from a summary change; shown in the summary; `data_patterns.hold_areas` adds
  the required "Delivery area" choice next to the delivery address.
- `PlanPatch.add_fields` (`FieldRequest`): a typed plan change adds fields as owner edits; the change prompt lists
  the site's record types.
- The brief review sees owner answers, delivery areas and visitor details.

**Checked** New tests: areas become a required choice; a typed change adds fields like the plan screen. Live, a new
"Ayesha Cakes Retest" with the round 4 request: summary "Delivers only to: DHA, Gulberg" with no "may not have
covered"; plan "Delivery area: DHA, Gulberg · required"; the typed change "customer should also tell cake flavour,
size in pounds and message on cake" added the three fields; build and all integration checks passed (47/47 links);
the order form asks the area (DHA/Gulberg) and the three fields; a forged "Bahria Town" order got 422 "Please check
'Delivery area'".

**Open** H18 (new): the notice rule showed "at least 1 day ahead (your answer)" although the owner wrote 2 days, and
a locked rule cannot be changed on the plan screen. The delivery question still recommends "Both" after "I only
deliver". H7-H17 remain (second pass).

---

## 2026-11-30 · Round 4 fixes, day 2: one list of items (H3, D-268)

**What**
- `agents/backend_generator/site_lists.py`: which list sections show a Site data table (`site_lists`), the column
  map, and the details the owner is asked for (`owner_fields`).
- Compiler: those sections read the rows when the page opens (`site_template/lib/site-lists.ts`), with the samples
  when FORGE cannot be reached; the category filter comes from the rows.
- Business details form, required count, sample banner and the plan's "details needed" use `owner_fields`.
- Item photos: a Photo column on items, services and rentals; upload in Site data
  (`POST /api/projects/{id}/data/photo-uploads`), served to the site only with its key
  (`GET /api/site-data/photos/{id}`, site route `app/api/photos/[id]`).

**Checked** New tests: the price list reads Site data (`test_frontend_compiler.py`), item photos reach only their
own site (`test_owner_data.py`); details tests updated (services now live in Site data). Type check of generated
sites passed. On Ayesha's Cakes after "Update my site": the form asks 8 required details instead of 10 (no menu or
order-form lists); the menu showed "Chocolate Fudge Cake, Rs. 3,500" from Site data with "Birthday" in the filter;
its "Order" opened the order form with that cake chosen.

**Open** Photos checked by test only: Ayesha's table was built before the Photo column (new builds have it). A
photo stays when its row is removed. After "Save" in Site data the table still shows the old row until a reload
(part of H13). Day 3: delivery areas (H6).

---

## 2026-11-30 · Round 4 fixes, day 1: H1, H2, H4, H5 (D-264 – D-267)

**What**
- Examiner testing round 4 (a home baker from start to end) written up: 17 gaps, H1-H17.
- H1: a refused plan change restores the field-edit base too.
- H2: "Order your cake" goes to the order page; the menu's "Order" opens it with the item chosen
  (`MenuCatalogGrid.orderHref`, `DataForm` reads `?item=`); `component_needs.json` rebuilt.
- H4: WhatsApp numbers in international form (`whatsapp_number`).
- H5: new Site data rows start from the column defaults ("Available" ticked).

**Checked** New tests in `test_data_edits.py` (H1), `test_frontend_compiler.py` (H2, H4) and `test_owner_data.py`
(H5); studio type check and lint clean. On Ayesha's Cakes after "Update my site": WhatsApp `wa.me/923001234567`,
"Order your cake" → /order, a menu "Order" opened `/order?item=...`, `?item=Sample name 1` chose that item, and
"Add" in Site data started with "Available" ticked. H1 checked by test only.

**Open** Day 2 (H3: one list of items, the menu reads Site data) and day 3 (H6: delivery areas). Until H3 the menu's
sample names do not match the order form's items, so the preselect only works for names in Site data.

---

## 2026-11-29 · Studio fixes, day 2: plan screen and refused changes (D-263)

**What**
- Plan screen: headline, then four summary tiles, then each part folded under a one-line summary.
- `fill_samples`: the headline and its alternatives show sample values, never raw placeholders.
- `refusal_reason`: a refused change says which rule it broke in plain words; data rules point to "What your site
  will keep"; the typed change returns to the box (`refused_change`) and the change is not counted.

**Checked** `test_planning.py` 83 passed (undo test now checks the reason, kept text and change count; new tests for
reasons and placeholders), `test_data_edits.py` passed, studio type check and lint clean.

Browser check on Umar's saved plan: tiles, folded parts and opening "Pages and sections" work; the headline of a plan
saved before this change reads "your business name" (the studio cleans old placeholders too).

**Open** That saved plan still shows its old refusal notice (stored with the plan). "Items in an order" counts as a
separate thing visitors send. (Fixed the same day: at a narrow window the header links overlapped the logo; the header now wraps them onto a second line.)

---

## 2026-11-29 · Studio fixes, day 1: business question and faster answers (D-261, D-262)

**What**
- A new question "What kind of business is it?" (kind G) right after the purpose when the business is not known
  yet; a typed answer gives the label, "It's not a business" marks the site personal. Asked once.
- "Just show information" stands alone: the server refuses it with other options; the question card clears the
  others when it is picked.
- Answers save the run once, when it pauses (durability "exit"); pooled Supabase connections are tested only
  after 30 s idle; a running request reads as "working" before its saved question.

**Checked** `test_clarification_flow.py` 22 passed (3 new), `test_slots.py` 13 passed, full suite passed, studio
type check clean. Umar's run replayed with the real model: Q1 purpose, Q2 "What kind of business is it?", Q3
visitor actions, then the summary. One option answer on Supabase: 12.5 s before, 2.3 s now (plus ~0.4 s to read the
state).

**Open** Day 2: the plan page (summary first, folded sections, `{business_name}` filled) and the refused-change
message. The answer still waits ~2-3 s on Supabase (one round trip ~0.3 s).

---

## 2026-11-28 · Business details form, day 2: "Update my site" (D-260)

**What**
- Migration 0010 applied to Supabase (with Umar's OK).
- `compile_site(..., details=)`: the owner's values are looked up by the same content keys as the samples and
  win where given; owner list rows keep only what the owner filled in; owner images (as `/uploads/` paths)
  replace stock photos; the navbar shows the logo (its `logoUrl` was always left out before); opening hours
  become the week the hours component reads; the sample banner goes when every required detail is in.
- `agents/content_merge/injector.py`: image files, ids turned into paths, model-written parts kept, the preview
  updated, pages saved, integration checks, production build when the gate is on.
- `POST /api/projects/{id}/details/apply`, one at a time per project, answering with each step.
- The preview and the build worker accept binary files; the Frontend Agent saves `forge/build.json` (business
  type) so the rebuild keeps the same stock photos.

**Checked** `tests/test_content_apply.py` 6 passed (values replace samples, unchanged without details, upload
paths, hours, no model call, the API end to end). A salon site with the real name, logo and services passed the
type check and production build (57 s).

**Open** Day 3: the studio page and a live check on Glow Salon.

---

## 2026-11-28 · Business details form, day 1: storage, checks and API (D-259)

**Why** Every site was built with sample content; the owner's real name, logo, phone, links, photos and lists had
nowhere to go (`agents/content_merge/` was an empty stub). Plan: `reports/FORGE business details plan.md`.

**What**
- Migration 0010: `business_details` (values per project) and `site_assets` (the owner's images), both deleted
  with the project. Kept apart from the agents' state; never sent to a model.
- `agents/content_merge/form_handler.py`: the form from the site's own `content_schema` (grouped: business,
  online, photos, lists, more), with widgets for social links and a week of opening hours; checks per type
  (phone, email, https-only links, social links on their own network, opening before closing, lengths, list
  items, image ids) and the D-255 code guard on the owner's text.
- `backend/routes/business_details.py`: load, save (all or part), upload, view and delete images. Owner only;
  the form follows the latest built plan; images told by their first bytes (PNG, JPEG, WebP; never SVG), 2.5 MB,
  20 per site.
- The body-size guard now gives the new image route the image limit (it would have cut uploads at 64 KB).

**Checked** `tests/test_content_form.py` and `tests/test_business_details_api.py` 21 passed; limits test added.

**Open** Day 2: put the details into the pages (compile with details, images in `public/uploads`). Migration 0010
on Supabase needs Umar's OK.

---

## 2026-11-27 · Claude as a second provider, day 1 (D-258)

**Why** The OpenRouter key stopped working, a Claude key was added, and research
(`reports/Claude models for FORGE tasks.md`) chose Sonnet 5.5 as the default with effort set per task.

**What**
- One `.env` line picks the provider: `LLM_PROVIDER=claude` or `vertex`. Each provider has its own models, so
  switching never mixes them.
- Claude through the official `anthropic` SDK. Strict structured output for schemas within Claude's limits (the
  clarification schemas, `SiteTexts`), and a checked tool path for the three planning schemas that exceed them.
- Per-task model, effort, output cap and thinking, all overridable in `.env`. No temperature (Claude 5 refuses it).
- Refusals are not retried; the monthly spend cap is never retried; a cut-off answer gets the corrective retry.
- Prompt caching; Claude prices in the cost table; a larger budget reserve for parallel custom parts.
- OpenRouter removed (provider, prices, `langchain-openai`).

**Checked**
- `tests/test_gateway.py` 30 passed (8 new Claude tests with a fake client).
- One real salon request on Claude planned: 7/7 rule tests, 3/3 owner answers, backend 3/3, **$0.037 and 122 s**
  (Gemini: about $0.03 and 50 s).
- Full suite 779 passed. One request API test failed only while the live Claude run shared the test database;
  alone it passes (9/9).

**Open** Day 2: probe, data and integration evaluations on Claude; the 122 s planning time; switch-back check;
studio build.

---

## 2026-11-26 · Examiner testing, round 3: the studio UI (D-257)

**What** Round 3 by hand in the studio: 12 checks passed, 8 weaknesses (2 medium). Fixes: a stale answer is a 409
with a plain message and the studio shows the current question; "couldn't reach FORGE" when the backend is down; no
request box while a request loads; the API refuses a blank request; the "Site data" intro only with storage; long
waits show the time and the usual duration; "Start over" clears the old build.

**Checked** Every fix in the studio (signed in); `tests/test_project_requests.py` 9 passed; studio type check and
lint clean.

---

## 2026-11-26 · Sharing the studio for testing (D-256)

**What** `scripts/share.py` starts two Cloudflare quick tunnels (studio, preview) and writes `.forge_share.json`;
while it exists the preview uses port 3100 and the studio shows its public address; the integration live check
keeps the local one. Both Next apps accept tunnel addresses in development. Guide in `docs/README.md`.

**Checked** `tests/test_preview_share.py` 2 passed; live integration and parallel tests 5 passed; studio type check
clean. Not yet tried through a real tunnel (cloudflared not installed).

---

## 2026-11-26 · Examiner testing, rounds 1-2: what FORGE will not build (D-255)

**What**
- `scripts/probe_chatbot.py` (examiner probes through the real graph) and `docs/examiner-testing.md` (the record).
- `agents/clarification/policy.py`: narrow code guard and card/CNIC masking; intake's `prohibited`,
  `two_businesses` and `account_action` kinds with plain replies; the API masks requests before storing them;
  "social-network" in the unsupported list.

**Checked** Round 1: 10 weaknesses (4 critical or high). Round 2: all harmful requests refused with the reason; 20
legal-but-sensitive businesses continue (one false refusal found and fixed); `tests/test_policy.py` 47 passed;
flow tests 66 passed.

**Open** Round 3 (the studio UI).

---

## 2026-11-25 · Integration Agent, day 4: the integration evaluation (I1)

**What** `scripts/run_integration_eval.py` (plans, builds for real with storage and a live preview, records checks,
the live check and branch times). Fix it found: a GET route on a visitor table without a booking rule is dropped.

**Checked** I1: 10 of 12 built, 386/386 links, live check 10/10, "ready" 10/10; 2 stopped at planning (model
variation). Planning tests 81 passed.

**Open** Commit; the report chapters (7, 9, 10) for the Database, Backend and Integration agents.

---

## 2026-11-25 · Integration Agent, day 3: the live check (D-254)

**What** `agents/integration/live.py`: lists, free times, a submission and a refusal through the site's own
routes on the preview, then the test rows deleted. Run by the Integration Agent after the code checks; the result
goes into `forge/integration.json` and decides "Your site is ready".

**Checked** `tests/test_integration_live.py` 2 passed (real preview, real API port, test database). Integration,
parallel and flow tests 35 passed.

Studio build (Glow Salon): 57/57 links, 2 test submissions saved through the site and removed, "Your site is ready".

**Open** Day 4: the integration evaluation, parallel timing.

---

## 2026-11-25 · Integration Agent, day 2: the agents in parallel (D-253)

**What**
- The build is four LangGraph nodes: `prepare_build` → (`data_step` ‖ `frontend_step`) → `integrate`.
- The preview key is made before the agents (memory only); `register` takes it.
- A database or backend failure lets the frontend finish; integration reports it.
- The studio's build panel shows one list per agent.

**Checked** `tests/test_orchestrator_parallel.py` 3 passed (overlap on two threads, failure path, usage);
the end-to-end flow test passes through the new nodes (40/40 links); studio type check and lint clean.

**Open** Day 3: the live check; a studio build to see the four groups.

---

## 2026-11-25 · Integration Agent, day 1: join and checks (D-252)

**What**
- `agents/integration/join.py`: one file list from the three parts (a path two parts wrote must match),
  `.env.example`, a manifest of every file and its writer.
- `agents/integration/checks.py`: I1-I12 on the site's files (forms, routes, tables, lists, items, consent, zod
  schemas, AI parts, page links, dashboard, environment).
- Custom parts may not call an API: prompt line and `accept()` refusal. The empty stubs `wire.py` and
  `env_builder.py` were removed.

**Checked** `tests/test_integration_checks.py` 15 passed (4 real plans fit; 11 planted faults caught); frontend
tests 74 passed.

**Open** Days 2-4: parallel agents, the live check, the evaluation.

---

## 2026-11-25 · Backend Agent, day 6: the evaluation's backend stage (D2)

**What**
- `scripts/run_data_eval.py` backend stage: real site-data calls per planned site (saved, wrong key, rule broken).
- Fixes found by it: long rule and trigger names (refused, and trigger order broken); GET routes on recipe tables
  take no visitor fields.

**Checked** D2: 7 of 12 planned, 36/36 rule tests, 8/8 owner answers, backend 23/24 (the groomer, fixed after,
3/3 offline). Full suite 697 passed before the fixes; compile, planning, backend and data-check tests 129 passed
after.

Then D-251: code adds a field for a visitor detail no field holds. **D3: 12 of 12 planned, backend 42/42.**

**Open** Commit; the Integration Agent plan.

---

## 2026-11-25 · Backend Agent, day 5: the owner's dashboard (D-250)

**What**
- Owner-only routes `/api/projects/{id}/data` (lists, rows, status moves, add, edit, remove, clear samples) in
  `backend/routes/owner_data.py`, with the service functions in `backend/services/site_data.py`.
- Studio page `/projects/{id}/data` (`SiteData.tsx`), reached from the header's "Site data" link.
- Sample clearing keeps only the sample rows real rows still use, and says how many.

**Checked** Live on Glow Salon: the real booking shown, New → Confirmed (only allowed moves offered), a stylist
added, 14 sample rows removed and 2 kept, the public stylist list updated. Owner tests 6, studio type check and
lint clean.

**Open** Day 6: the evaluation's backend stage (D2), full suite.

---

## 2026-11-24 · Backend Agent, day 4: a live booking (D-247 - D-249)

**What**
- Migration 0009 on Supabase (with Umar's OK); local `forge_sites` for site storage; `.env` switches.
- A fresh preview key when a project is reopened.
- `DataForm` for any section a recipe POST route serves.
- Keys cached and rate limits counted in memory (Supabase connections took about 7 s).
- The site waits 20 s; missing fields get the owner's wording.

**Checked** Live in the studio and the Glow Salon preview:
- free times shown, a booking saved as New with its end time;
- a double booking and a Sunday booking refused in plain words.

Tests: backend agent 10, site data 16.

**Open** KI-40 - KI-42; days 5-6.

---

## 2026-11-24 · Backend Agent, day 3: DataForm (D-249)

**What** `site_template/components/DataForm.tsx`; the compiler renders it for recipe form sections and writes
`lib/schemas.ts`.

**Checked** A full salon site with `DataForm` type-checks and builds for production; full suite 688 passed; studio
type check clean.

**Open** Day 4 needs migration 0009 on FORGE's database and the `.env` switches.

---

## 2026-11-24 · Backend Agent, day 2: availability, the Backend Agent's files, the backend gate (D-247, D-248)

**What**
- `site_data.availability` and its route.
- `agents/backend_generator/agent.py` and `gate.py`; the old stubs removed.
- Site template: `lib/forge.ts`, `lib/schemas.ts`, `app/api/data/[table]/route.ts`, `.../availability/route.ts`;
  `lib/store.ts` removed.
- Planning: real route paths, missing recipe POST routes made by code.
- `build_site` runs the Database, Backend and Frontend agents in turn.

**Checked** `tests/test_backend_agent.py` (7, incl. a real type-check and the gate on local PostgreSQL); full suite
687 passed.

**Open** Days 3-6 (journal #34).

---

## 2026-11-24 · Backend Agent, day 1: storage registry and the site data API (D-247)

**What**
- Migration 0009 `site_storage`; `SiteStorage` table.
- `provision.register` / `new_preview_key`; owners may delete rows of their own lists (grant).
- `backend/services/site_data.py` and `backend/routes/site_data.py`.
- The contract marks visitor fields.
- Settings `SITE_DB_URL`, `FORGE_API_URL` and the site rate limits.
- The preview gets `FORGE_SITE_KEY` from memory.

**Why** The plan approved on 2026-11-24 (`D:\FYP\reports\FORGE Backend Agent plan.md`).

**Checked** `tests/test_site_data.py` (14, local PostgreSQL); full suite 679 passed.

**Open** Days 2-6 (journal #34).

---

## 2026-11-23 · Details visitors give are kept (D-246)

**What**
- `IntakeOutput.visitor_details`, stored on the clarification state and the brief, with a summary line.
- A planner rule; plan check 30 with `data_patterns.detail_covered`.

**Why** The pet groomer's request named the pet's name, breed and age, and the plan had none of them: they were
lost in clarification.

**Checked** New tests for check 30, the matching and the summary line; 583 tests without the database pass. Live:
the plan added `pet_name`, `breed` and `age`. The full data set is being rerun.

---

## 2026-11-23 · Database Agent, day 7: data evaluation (D-242 - D-245)

**What**
- `scripts/data_briefs.json` (12 requests, six families) and `scripts/run_data_eval.py`, which plans each one,
  stops at the plan screen and proves its data with the database gate.
- Evaluations no longer start previews or builds (`run_eval.py`); the simulated owner answers data questions.
- A catalogue list that clashes with another recipe's own list gives way (`data_patterns.expand`).

**Why** The report needs evidence that owners get the data they need, with every rule enforced.

**Checked** D1: 11 of 12 planned, 50 of 50 rule tests, 17 of 17 owner answers kept, 100% coverage
(`docs/eval-runs/data01_first_baseline.json`). Full suite green.

**Open** Pet groomer rerun after the rate limit; KI-35, KI-38, KI-39.

---

## 2026-11-22 · Database Agent, day 6: "What your site will keep" (D-244)

**What**
- `agents/planning/data_edits.py`: add or remove fields, required or optional, rules on or off, rule numbers, undo
  (replayed edits), and the screen view.
- `data_edit` decision on `POST /plan`; `assemble.route_fields` keeps routes and form rules in step with the edits.
- `DataKeep.tsx` panel on the plan screen.
- Locking only when every answer behind it is the owner's; settings lists not edited.

**Checked** 21 tests; studio type check and lint; live Glow Salon run (questions, panel, add, number, undo, build
with database files).

**Open** KI-39 (edits about 10 s); day 7: data evaluation.

---

## 2026-11-22 · Database Agent, days 4-5: SQL compiler, gate, own schema per site (D-243, D-245)

**What**
- `agents/database_generator/`:
  - `compile.py`: `schema.sql`, `schema.json` and a Mermaid ER diagram, by code only;
  - `seed.py`: sample rows that pass every rule;
  - `gate.py`: a scratch schema, one breaking attempt per rule, rolled back;
  - `provision.py`: `site_<project>` and its role; a rebuild keeps real data; `drop`;
  - `agent.py`: the build step.
- `build_site` runs the Database Agent before the Frontend Agent.
- `FORGE_DATABASE` / `RunConfig.database`; deleting a project drops its storage.
- Planner: worked-out fields (`end_at`, `status`) are not asked of visitors.
- Test database: local `forge_test` created; the dead `TEST_DATABASE_URL` line commented out; the old database
  tests repaired (streaming fakes, background session).

**Why** The Database Agent must turn the owner's data choices into real, safe storage, with proof.

**Checked** 29 compiler, 17 gate (every recipe × every switch value on PostgreSQL), 7 provisioning and agent tests;
full suite incl. database tests: 639 passed.

**Open** KI-35 - KI-38. Day 6: review panel (journal #33).

---

## 2026-11-22 · Database Agent, days 2-3: data checks, data questions, planning call 2 (D-242, D-244)

**What**
- Plan checks 24-29 (`checks._data_model`); `BuildPlan.data_recipes` and `data_problems`.
- Kind-F data questions (`slots.data_gap`), `data_choices`, and one summary line per answer.
- Planning call 2 returns recipes, switches, renames, extra fields and custom record types (`planning/schemas.py`);
  `data_patterns.build` and `prompt_view`; prompt rewritten; `DATA_STARTERS` removed.
- Code sets the route fields of recipe record types, and a recipe's record types stay together.

**Why** Owners shape the data; the model only picks from menus.

**Checked** New tests for checks 24-29, data questions, a salon planned from the recipe, and check 29; the full
fast suite passes (523). Live: 6 requests gave 5 of 6 planned; after the route-field fix, 3 of 3 planned with
100% coverage (scripts/runs/eval_vertex_20261122_193714.json). Those runs were slow because evaluations
also built the site after approval (fixed on day 7, journal #33 step 14).

**Open** Day 4: SQL compiler (journal #33).

---

## 2026-11-22 · Database Agent, day 1: data model v2 and recipes (D-242)

**What**
- `agents/state.py`:
  - data model v2: field options, links, on-delete, unique, default, min/max, locked;
  - `DataRule` with 11 rule kinds; record type role, label and recipe;
  - limits raised; `ClarifiedBrief.data_choices`; question kind F.
- `components/data_patterns.json`: 14 recipes in 6 families, with switches and questions.
- `agents/planning/data_patterns.py`: expansion, rule sentences, compile-safety checks (20-23, 26).

**Why** Owners must shape complex data, and code must be able to enforce every rule. Plan:
`D:\FYP\reports\FORGE Database Agent plan.md`.

**Checked** `tests/test_data_patterns.py` (29 tests: every recipe with every combination of switch values);
the full fast suite passes (513).

**Open** Day 2: planner checks 24-28. Days 3-7: planning call 2, data questions, SQL compiler, gate, review
panel, evaluation (journal #33).

---

## 2026-11-20 · Frontend Agent: custom parts written by the model (D-228 - D-230, D-241)

**What** The rest of the Frontend Agent (Phase 3 items 3.4 - 3.6, 3.8):
- `custom_writer.py`: one model call per custom part or showcase section, at most 3 at once, prompt rendered from
  the plan; props interface written by code from the part's needs; replies accepted only inside the part's folder
  with the right export.
- `postprocess.py`: imports, icons (checked against the installed list), colours, paths, packages, and a keyboard
  check for clickable divs.
- `gate.py`: a code-checks layer (at most 2 rounds), then type check and production build with "Did you mean" fixed
  by code, up to 4 model fix rounds per part (a worse fix discarded), and a fallback section for a part that still
  fails.
- `compiler.py` imports written parts; `agent.py` writes, cleans and gates them and returns their cost to the run;
  gateway tasks `frontend_custom` / `frontend_fix`.
- `scripts/run_builder_eval.py` + `scripts/builder_briefs.json` (9 requests) and the model-written parts saved under
  `scripts/runs/builder_parts/`.
- Preview: a fresh folder per start; sample prices and names made useful for interactive parts.

**Why** Custom parts are the only model-written code; they must be built and checked like the rest, and the report
needs real builder numbers (Chapters 7 and 9).

**Checked** New tests: writer contract 4, post-processors 5, gate 7; all fast tests pass; all 49 library parts still
type-check. Builder evaluation B1: 9 of 9 sites built first time, 3 of 3 custom parts in site, 97% of files by code.
Looked at the parts in the browser (calculator totals correctly, keyboard-reachable after the fix).

**Open** KI-34 (fix rounds and fallbacks not yet exercised live); journal #32.

---

## 2026-11-15 · Reopening a built site; database connection limits

**What** Reopening a built project showed no site (reported by Umar). Fixed the studio's reopen (it checked status
`complete`; a built request is `planned`) so it always asks the backend for a live preview, which restarts it from the
saved files. While testing, found Supabase's session pooler limit (15 clients, `EMAXCONNSESSION`): FORGE's three
pools could open 23, and restarts and network drops left stuck sessions. Capped the pools (app engine 6,
checkpointer 4, file store 2), made the checkpointer and file store test pooled connections before use, and the
preview route answers 503 instead of crashing when the database is unreachable. Ended the 15 stuck sessions (with
Umar's OK).

**Checked** Reopened the built law-firm project: the live site came back in the studio. Affected tests pass.

**Open** None from this; journal issue 31, steps 17–24.

---

## 2026-11-15 · The frontend agent, with a live preview (D-240)

**What** Phase 3 Group 3, item 3.1 plus a live preview, for the supervisor demo. Backend and database agents wait.
- `agents/frontend_generator/compiler.py`: an approved plan in, the site's files out, no model call (globals.css from
  the theme, layout with the direction and site-wide parts, one page per route with props as JSON literals,
  not-found, sitemap, robots, content/site.json). Props from the plan's texts, sample content shaped to each input's
  type, settings shaped to their type, links and menu from the pages, breadcrumbs, readable placeholder samples.
  Custom parts show a call-to-action fallback until the custom-part writer exists. Old stubs deleted.
- `agents/frontend_generator/photos.py`: photo dealer (stock photos once a key exists; theme-tinted placeholders now).
- `agents/frontend_generator/agent.py`: the run: input summary event, compile, file store, live preview, gate.
- `agents/preview.py`: `next dev --webpack` in a worker folder; pages written one by one update the open page.
- `build_site` calls the agent; `RunConfig.preview/build_gate` from `FORGE_PREVIEW`/`FORGE_BUILD_GATE` (off by
  default, so tests never start servers). Backend reload watches only code; previews stopped on shutdown;
  `POST .../preview` restarts a preview from the saved files.
- Studio: `BuildPanel` (progress, "what the frontend agent received", live preview frame), replay on reopen.
- `scripts/frontend_demo.py`: the same run outside the studio, the demo backup.

**Why** The demo needs one live run from request to running site; every file made by code can be type-checked.

**Checked** 11 frontend tests (9 compiler unit tests; all 49 components type-check with compiler-made props, settings
fed as strings like the planner); all non-database tests pass. Real salon plan: type check and production build pass.
Full run in the studio (Italian restaurant): questions, brief, plan, approval, 11 files, live preview, type check 4 s,
production build 20 s.

**Open** KI-30 (forms store nothing), KI-31 (photos need an Unsplash key), KI-32 (preview restart not checked end to
end), KI-33 (home page with only a hero). Journal: issue 31.

---

## 2026-11-15 · Design variety: code deals the direction (D-239)

**What** Fixed KI-29. Research first (`D:/FYP/reports/Reducing sameness in AI site designs.md`, four subagents):
a tuned model asked once returns its favourite look, so the random draws move into code.
- `components/design_presets.json`: 8 business families plus general, 4 curated presets each (4–5 fixed choices),
  presets of a family share at most 3 fixed choices.
- `agents/planning/direction.py`: family from the business type, a seeded preset pick that favours the least-used
  preset among recent sites of that family, open choices drawn in the family's range, `settle` for the model's at
  most 2 reasoned changes (in range, not on a locked choice) and the footer from page count.
- The planner deals the start once per site and passes it to the site-design call; `build_plan` settles the
  model's direction against it. A reference site's measured choices (corners, image corners, bands, headline size)
  override and lock; `reference_style.py` gained those three new measurements.
- `run_eval.py`: variety metrics (same- vs cross-family match over the 8 varied choices, most-common option per
  choice, model change rate), and it now writes the rows before the summary so a summary bug cannot lose a run.

**Why** Left free, the model gave every site nearly the same look (83% → 70–74%); prompts did not move it (D-239).

**Checked** 96 direction/planning tests and all 451 non-database tests pass. Evaluation run 9: direction sameness
**44%** (near the ~40% random floor), was ~70%; hero split 26% (was 74%); 30 of 36 presets used; real correctness
98.1% (3 of 4 wrong were Gemini rate-limit outages, 1 real SEO-length failure). References: 2 of 3 applied and
locked their measured choices.

**Open**
- Images still 74% rounded; the model spends its edits on corners (35%) and images (33%), pulling toward soft and
  rounded. Under target, so watched, not fixed.
- content-01: SEO description over 160 characters in one run (issue 30, same class as issue 28).
- Reference measurement is flaky on plain sites (ref-01 Craigslist); it falls back to the preset, by design. The
  extractor still needs hand-tuning on ~15 labelled sites (plan section 5).
- Visual side-by-side test of 8 built sites waits on the Group 3 builders.

---

## 2026-11-14 · Evaluation before Group 3, reference fix

**What** Evaluation run 7 (81 runs) with a new "style reference" group (ref-01..03 in `scripts/eval_briefs.json`:
café briefs pointing at craigslist.org, linear.app, stripe.com). The reference did not shape the plan, so:
`reference_style` now measures `corners` from every button; `brief.style_reference` carries it; the planner prompt
names it; `assemble._follow_reference` applies it in code (D-238). Run 8 tried business-type examples in the
direction guidance; it made no difference and was reverted.

**Why** Group 3's builders turn plans into code, so the plans were measured first (D-237 had not been measured).

**Checked** Tests: everything passes except the 62 that need the test database (down). New tests: corners from
unfilled buttons; reference corners win over the model. Runs 7–8: 98.7% and 97.7% correct leaving out network drops.

**Open**
- Live check of D-238: the network dropped site reads during the re-runs, so no run reached planning with a reference.
- KI-29 without a reference: 70–74% direction sameness; prompt wording does not move it (issue 27).
- personal-02: search title over 60 characters in 1 run of 3 (issue 28). forms-03 still plans a contact form.
- The runner counts network drops as wrong plans (issue 29).

**Docs** New `docs/problem-journal.md`: every issue 1–29 worked through step by step (symptom, each try and what
it showed, fix, check, status) and the lessons learned; linked from `README.md` and `progress.md`.

---

## 2026-11-14 · Phase 3 Group 2: plan upgrades

**What** Group 2 of `D:/FYP/reports/FORGE Phase 3 builder plan.md`.
- **2.1 Variants** (D-224): `variant` on 12 components (Hero 4, About, Testimonials, CTA, Services, Features,
  Gallery, Contact, FAQ 3 each; Team, Pricing, Footer 2 each); all 49 components type-check; Needs List regenerated.
- **2.2 Design direction** (D-224): `DesignDirection` in the plan, chosen in the site-design call; mapped to CSS in
  `site_template/app/direction.css` by data attributes on `<body>` (spacing, corners and type are Tailwind 4
  variables, so no component code); hero and footer variants come from it. Checked in the browser with two
  directions (computed styles: spacing, radius, type size, surfaces, alternating bands, heading accents, layouts).
- **2.3–2.4 Showcase sections and variety** (D-224): `showcase` reason on a section (at most 2); code switches the
  variant of a section that would repeat its neighbour's layout family; check 19 flags an unchosen direction or too
  many showcases.
- **2.5–2.6 Custom parts** (KI-07 fixed, D-228): a custom spec lists the fields it `sends` and becomes a form; its
  file path and export name are fixed by code (`components/custom/<id>/<id>.tsx`).
- **2.7 Sample content** (D-225): an obvious sample for every business-details field in the plan.
- **2.8 Sameness score** in `run_eval.py` and evaluation run 6.

**Why** Plans must carry the creative choices and the full contract the builders will execute.

**Checked** 435 tests pass (database tests not run); evaluation run 6: 98.6% correct; one failure fixed after the
run (search descriptions now required text). Variants cut section sameness by about a quarter.

**Open**
- **KI-29** (the model picks nearly the same design direction for every site, 83% match between different
  businesses) decided the same day → **D-237**: the brief carries the user's style reference (website or
  screenshot), and the site-design call designs the direction from it first.
- forms-03 still plans a contact form where lead capture was expected.

---

## 2026-11-14 · Phase 3 Group 1: groundwork

**What** Group 1 of `D:/FYP/reports/FORGE Phase 3 builder plan.md`, approved the same day.
- **1.1 Spike.** Server: the site template with all 49 catalogue components type-checks in 7.5 s and builds with
  Turbopack in 40 s (about 48 s together, under the 60 s target). Browser: WebContainers never finished installing
  Next.js in the app's built-in browser; in Chrome it booted in 10 s, installed in 74 s, served the page at 90 s and
  rendered correctly with `next dev --webpack`. An exported package snapshot is 290 MB (64 MB compressed) and must be
  made inside a WebContainer. → D-232 stands.
- **1.2 Site template** (`site_template/`) → **D-235**: Next.js 16.4.6, Tailwind 4 through PostCSS, the 9 shadcn
  parts the catalogue imports, `lib/utils.ts`, `lib/store.ts` skeleton, default theme tokens, a sample page.
- **1.3 Package cache**: the template's `node_modules` installed once (a fresh install took 2 minutes); every build
  links it.
- **1.4 Build worker** (`agents/build_worker.py`) → D-231: folder per build, catalogue copied in, shared packages
  linked, protected template and catalogue files, no secrets in the environment, time limit with process-tree kill,
  tool errors parsed into file, line and message, a queue (2 at once, one per user).
- **1.5 File store** → D-234, **D-236**: table `generated_files` (migration 0008), memory and PostgreSQL stores,
  manifest in `FileRef` (new `written_by`).
- **1.6 Background builds** → D-233: graph step `build_site` (saves the approved plan as `forge/plan.json` and sends
  progress until the builders exist); approving the plan starts the run in the background; `GET .../events` streams
  progress; the studio shows the lines; a build cut off by a restart starts again at start-up.
- **1.7 Gateway for code** → D-228: `call_files` (`<file path>` blocks, one corrective retry) and
  `call_files_parallel` (at most 3, the budget counts calls still running).
- **1.8 Embeds** → KI-17 fixed: allow-lists in `VideoSection` and `LocationMap`.
- **1.9** Stack decision logged (D-235); AWS reminder set for 2026-12-01.

**Why** The builders (Group 3) need a template, a place to build, a place to keep files and a way to run long jobs.

**Checked** 424 tests pass (new: build worker 9 incl. a real full build, file store, events, gateway file mode and
parallel budget, full run through the build step); database tests not run (test database down). Frontend type check
and lint pass. Spike measured in Chrome.

**Open**
- Migration 0008 applied to the app database (2026-11-14); try plan approval live in the studio.
- FORGE's studio upgraded to Next.js 16.4.6 the same day (KI-26 fixed).
- Measure preview start-up from the package snapshot (Group 3, item 3.7).
- Group 2 (plan upgrades) next.

---

## 2026-11-14 · Phase 3 plan (builders), research only

**What** A full Phase 3 plan in `D:/FYP/reports/FORGE Phase 3 builder plan.md`: 15 problems, each with the evidence, the options and the choice; work order
(Group 1 groundwork, Group 2 plan upgrades, Group 3 builders
later). Decisions **D-224 to D-234** logged as Proposed. Progress log added (`docs/progress.md`, a97f31c).

**Why** The team asked for the problems, the possible solutions and the chosen ones before any builder is written,
and raised a concern that building by code makes sites look alike.

**Found by the research**
- Next.js 16 builds with Turbopack by default, and Turbopack does not run on WebAssembly, so the WebContainers preview
  must use `--webpack` (KI-24); WebContainers needs a commercial licence for for-profit production (KI-25).
- Only 13 of the 49 components have any layout setting; 2026 studies find model-made UIs converge, so variety must be
  designed in (D-224).

**Changed in review with the team (same day)**
- Per-site key: the generated site's backend calls FORGE with a secret key kept on its server; FORGE stores only the
  hash, accepts submissions only for that project, rate-limits per site; the preview has no key (D-227).
- Custom parts written in parallel, at most 3 at a time, instead of one after another: style consistency comes from
  the shared design direction and tokens (D-228).
- Up to 4 fix rounds instead of 2; code applies the compiler's single suggested fix first; a part that still fails
  falls back to a catalogue section (D-230).
- Preview: one package snapshot served as a static file, prefetched in the background when the user confirms the
  brief (not at login; skipped in data-saving mode) (D-232).
- Parked for later research: a tool-using (MCP-style) fix agent, once the build gate works.

- Work order regrouped into three groups (Group 1 groundwork, Group 2 plan upgrades, Group 3 builders); every
  problem P1–P15 and decision D-224 – D-234 is mapped to an item, with a list of what is not in Phase 3.

Plan saved as Markdown and PDF: `D:/FYP/reports/FORGE Phase 3 builder plan.md` / `.pdf`.

**Open** Approval of D-224 – D-234; then Group 1 item 1.1, the spike that decides whether WebContainers can run the preview.

---

## 2026-11-13 · Phase 2: raise brief and plan quality

**What** Phase 2 of the roadmap in `D:/FYP/reports/FORGE architecture lessons from peers.md`, plus the four issues the
baseline found. The team decided sites are English only, so the planned site-language field was dropped.
- **Defaults instead of FAILED** → **D-219** (supersedes D-112): `slots.apply_defaults`.
- **Patch-only fix rounds and section-scoped changes** → **D-220**: `PlanPatch`, `assemble.apply_patch`; texts of
  unchanged sections kept after a change; a change whose text fails is undone.
- **SEO head on every page, a 404 page, checks 17 and 18, accessibility rules** → **D-221**.
- **Audience, content notes and style notes in the brief; English-only copy** → **D-222**.
- **Hero relevance never ends planning; plural stems; button names; link names; output-token cap** → **D-223**
  (KI-20 to KI-23).
- Assumptions on the plan screen now include the brief's (the "You decide" choices and the new defaults).

**Why** Planning used to fail on recoverable gaps and on one strict text rule, regenerate whole plans to fix one
item, rewrite all copy for one change, and leave SEO and accessibility to chance.

**Checked** 20 new tests; 405 pass (database tests not run: test database down). Evaluation re-run on Gemini, same
24 briefs x 3 (`scripts/runs/eval_vertex_20261113_193151.json`):

| Gemini, 72 runs each (24 briefs x 3) | Baseline (after Phase 1) | After Phase 2 |
|---|---|---|
| Correct outcome | 93.1% | **100%** |
| Valid plans | 92.4% | **100%** |
| Must-feature coverage | 92.0% | **97.8%** |
| Questions per run | 0.57 | 0.46 |
| Fix rounds per run | 0 | 0 |
| Model calls per run | 7.8 | 7.75 |
| Cost per run (total) | $0.027 ($1.97) | $0.030 ($2.18), the extra search titles and descriptions |
| Time per run | 47 s | 51 s |
| Failures | 5 (hero relevance rule) | 0; the only miss: forms-03 plans a contact form instead of the lead-capture form, 3 of 3 runs |

**Open**
- forms-03: the plan uses the contact form where the brief expected lead capture (planner choice or expectation; look
  at it with the brief owner).
- Phase 3 (builders) next. Raised while discussing it: building sites by code from the plan risks look-alike sites
  (SL-13); proposal to add component variants and a model-chosen design direction to the plan before the builders.

---

## 2026-11-13 · Evaluation baseline and OpenRouter comparison

**What**
- Langfuse connected (keys in `.env`); every evaluation run is traced with the tags `eval`, the provider, the brief id
  and its group.
- **Bug found by the first baseline run**: 71 of 72 runs failed at once with "GOOGLE_API_KEY is set". The Google SDK
  puts the key in `GOOGLE_API_KEY` for a moment while it builds a Vertex client; with 3 runs in parallel, another
  thread's safety check saw it. Clients are now built one at a time (`gateway._CLIENT_LOCK`); the studio would have hit
  the same failure with two users at once. Test: 40 clients built from 8 threads.
- **OpenRouter in the gateway** → **D-218**: `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY`, `langchain-openai==1.7.0`,
  prices of the 5 allowed models (from openrouter.ai, 2026-11-13). All 4 tried models return valid structured output.
- **Baseline and comparison**, 24 briefs x 3 runs per provider:

| 72 runs each (24 briefs x 3) | Gemini: 2.5 Pro (planning) + 3.8 Flash (clarification) | OpenRouter: MiMo v2.6 Pro (planning) + GPT-6 Luna (clarification) |
|---|---|---|
| Correct outcome | 93.1% | 93.1% |
| Valid plans (briefs that should plan) | 92.4% | 92.4% |
| Must-feature coverage | 92.0% | 89.9% |
| Fix rounds per run | 0 | 0.28 |
| Model calls per run | 7.8 | 5.1 |
| Cost per run (total) | $0.027 ($1.97) | $0.009 ($0.68) |
| Time per run | 47 s | 134 s (booking briefs 420 s) |
| Failures | 5, all the hero relevance rule (check 7) | dropped must sections (check 3), data links written as `x_id -> table` (check 9), a button rule misfire, one reply cut at 131k tokens |

**Why** Phase 1 asked for baseline numbers; the OpenRouter key offered cheaper models, so both were measured on the
same set before choosing.

**Decision** Gemini stays the default (D-218); OpenRouter is one `.env` change away.

**Checked** 2 new gateway tests (OpenRouter client; parallel Vertex clients); full suite passes except the 61
database tests (test database down). Results: `scripts/runs/eval_20261113_130210.json` (Gemini) and
`scripts/runs/eval_openrouter_20261113_133943.json` (gitignored).

**Open**
- New issues from the runs: KI-20 (hero relevance rule, every Gemini failure), KI-21 (`cta_body` read as a button),
  KI-22 (link format), KI-23 (no output-token limit).
- The OpenRouter key expires on 2026-12-05.

---

## 2026-11-13 · Phase 1: make runs visible and measurable

**What** Phase 1 of the roadmap in `D:/FYP/reports/FORGE architecture lessons from peers.md`.
- **Tracing** → **D-215**: `agents/tracing.py` builds each run's config with a Langfuse callback handler when the
  `LANGFUSE_*` keys are set; used by the studio API (`backend/routes/requests.py`), `run_forge_once.py` and the
  evaluation runner. `langfuse==5.1.0` added to `requirements.txt`.
- **Cost and spending cap** → **D-216**: price table and cost per call in `gateway.py`; `max_run_cost_usd` ($1.00)
  checked before every call; a spent budget ends the run as failed with its own message. Found while testing: the
  planning subgraph never sees the run total (its input leaves out `usage`, FX-01), so the retrieval step now hands
  Planning what was already spent (`PlanningState.spent_before_usd`).
- **Evaluation set** → **D-217**: `scripts/eval_briefs.json` (24 briefs) and `scripts/run_eval.py`.

**Why** Without traces a failed run had to be read out of checkpoints by hand; without a cost cap a builder loop
could spend the credits; without fixed briefs and numbers no change can be shown to be an improvement, and the
thesis needs measured results.

**Checked** 33 new tests (cost, budget refusal, budget hand-over to Planning, tracing on and off, every brief uses
real catalogue ids): 385 pass; the 61 database tests were not run (test database down). One live evaluation run
(booking-01): planned correctly, 0 questions, 8 model calls, $0.030, 42 s.

**Open**
- Create the Langfuse project and put its keys in `.env` (tracing is off until then).
- Run the full baseline (24 briefs × 3, about $2–4) and record the numbers here.
- Prices of `gemini-3.1-flash-lite` not published; priced as Flash for now.

---

## 2026-11-13 · Phase 0: stop losing valid runs

**What** Phase 0 of the roadmap in `D:/FYP/reports/FORGE architecture lessons from peers.md`: the bugs that end
good runs or quietly spoil plans, plus two scope changes the team made while approving it.
- **No page limit, no test cap** → **D-212**. Removed `max_pages` and `max_test_cases` with every use (page-limit
  question and answer, brief check, planning check 1, prompts, test trimming). Fixes KI-04 and KI-05.
- **Precise capability matching** (KI-01): the safety net matches whole words, and short all-caps names (POS, UPS,
  TCS) only in capitals. "Open job positions", "Daily soups special" and "Striped kurta range" stay custom features.
- **Custom feature ids** (KI-06): from the name when it gives one, otherwise from the item id; a repeat gets the
  item id added. Urdu and emoji names no longer collide on `custom-item`.
- **Button verbs** (KI-16): "Let's talk" reads as *let*; accept, decline, donate, enroll, register and a few more
  are allowed.
- **Owner lists per component** (KI-02) → **D-213**.
- **Plan code fixes** (KI-03, KI-11, KI-14): `tidy` lower-cases every page reference; `complete_data` keeps linked
  stored types all the way down; required texts the model leaves empty go to the rewrite round; the data prompt
  asks for `feature_ids`. Done inside the existing `tidy`, `complete_data` and `texts` instead of a new
  `normalise_plan` node, which is less code for the same effect.
- **Strict fix guard** (KI-19) → **D-214**.

**Why** Each item ended a run the user had already invested in, or gave builders a wrong plan. The research found
that deterministic gates must be precise, because a wrong rule fires the same way every time and no retry saves it.

**Checked** 17 new tests (one or more per item): 352 pass; the 61 database tests were not run (test database down).

**Open**
- Re-run the bakery and salon requests live.
- Not changed: custom-feature limit (5), API routes (10), stored types (6), one plan change.
- Next: Phase 1 (tracing, cost per run, evaluation set).

---

## 2026-11-08 · Live planning tests, data-contract fixes, project audit, this documentation

**What**
- First live runs of the Planning Agent through the studio (hair salon, bakery). Three runs failed with
  "We could not finish planning your site"; each was traced from its saved checkpoint:
  - req_ec94cad5cb4e: the model gave Home the route `/home`; two fix rounds kept it → **D-210**.
  - req_c89c88eead73 and req_ec38c1bbb3d4: good first designs failed check 8 (POST routes with empty
    `used_by`, feature ids in `used_by`, no form rules); Flash fix rounds then rewrote the plans badly
    (one hero section; no sections at all) → **D-209, D-211**.
- Fixes: code forces Home to `/` and numbers the menu; `complete_data` finishes the data contract; a fix
  round that adds problems is thrown away; fix rounds use `gemini-2.5-pro`; clearer data prompt.
- Full audit of the Clarification Agent, Planning Agent, catalogue scope and comparable AI builders:
  report `D:/FYP/reports/FORGE agent scope review.md` (notes in `D:/FYP/research_notes/FORGE agent scope review/`).
  Its open bugs and limits are tracked in `known-issues.md`.
- Documentation system set up (`docs/`): the decision log moved here from the v6 plan, this work log,
  known issues, and the logging rules in `README.md`.

**Why** Live runs showed the model's designs were good but small rule gaps ended planning; code can
apply fixed rules exactly, while model fix rounds were unreliable (also found in research: self-repair
without outside feedback often makes output worse).

**Checked** Both failed live designs reproduced as tests now pass every check with no fix round;
a test proves a worse fix is discarded; 335 tests pass (61 database tests not run: test database down).

**Open**
- Re-run the bakery and salon requests live to confirm 3 model calls and a plan screen.
- Work through `known-issues.md` (quick fixes first).
- Commits: f06eda9 (planning fixes, D-209 – D-211) and the docs commit that added this folder.

---

## 2026-11-04 · Planning Agent built and wired into the run (Phases 4–6), first live testing

**What**
- Phase 4 (8ac55c2): planning subgraph in `agents/planning/`: input check and fixed parts in code,
  3 model calls (site design, data and API, text), 16 code checks, up to 2 fix rounds, one text rewrite,
  plan-approval pause with one change, freeze → **D-204**. Website text pitch rules: hero tied to the
  business, no generic phrases, no invented facts, button verbs, no repeated titles → **D-205**.
- Phase 5 (b04c43b): the run continues after the brief: retrieval → planning → stops at GENERATING.
  New statuses `awaiting_plan_approval` and `planned` (migration 0007), `POST .../plan`, plan screen
  `PlanReview.tsx`, steps Describe · Answer · Confirm · Plan · Build → **D-206**. A bug found while
  testing: the planning subgraph sent the run's whole usage total back, counting calls twice; fixed with
  an input schema without `usage`.
- Phase 6 (55acfcc): backend and agents READMEs, project status, benchmark wording ("comparing
  candidate LLMs", not a single-agent baseline).
- Studio fixes (d782331): reload the real state after a 409 → **D-207**; extension attributes on
  `<body>` → **D-208**.
- Migration 0007 applied to the app database (after Supabase un-paused it).
- Model probe on Vertex AI: only `gemini-2.5-pro` and `gemini-3.1-pro-preview` answer among Pro models;
  `PLANNING_MODEL=gemini-2.5-pro` set in `.env`.
- Local run setup: `D:/FYP/.claude/launch.json` starts the backend (`python -m backend.main`) and the
  frontend (`npm run dev`); outside the repo.

**Why** Plan v2 (`D:/FYP/reports/Planning Agent plan v2.pdf`): a strong model designs, code places fixed
parts and checks everything, the user approves before building. One run per request keeps pauses,
resume and Start over working for every step.

**Checked** 331 tests pass; full-graph test goes confirm → plan → approve → GENERATING. Database route
tests written but not run (test database paused).

**Open** Builder agents (frontend, backend, database) are stubs; business details form not built.

---

## 2026-11-03 · Context Retrieval (Phase 3)

**What** (c53acd4) Code-only retrieval in `agents/retrieval/ranker.py`: a catalogued feature gets every
component of its feature; a custom feature gets up to 3 close keyword matches or none. `Catalogue` now
carries each component's details → **D-203**.

**Why** With 46 components the catalogue already knows the answer; embeddings would add a dependency
and a model call for little gain.

**Checked** 5 retrieval tests.

---

## 2026-11-02 · Component Needs List and typed Build Plan (Phases 1–2)

**What**
- Phase 1 (e62303c): `components/component_needs.json`, generated from the components' TypeScript props
  by `build_component_needs.py`: every input's kind (copy, fact, list, image, setting, live, code),
  type, required flag, length limit and content key; 49 components, 372 inputs → **D-201**.
- Phase 2 (778bedb): typed `BuildPlan` in `agents/state.py` (pages, sections, custom specs with their own
  needs, form fields, text slots, data entities, API routes, form rules, dashboard views, work plan, test
  map), the `planning` working slice, plan views per generator, new limits, `STATE_VERSION` 2 → **D-202**.
- Planning requirements added by the team: custom components get needs of the same kinds as catalogue
  ones; website text, especially the hero headline, must be a strong pitch for the exact business type.

**Why** The planner must know what every part needs to render fully (business details form, text,
no-empty-component check); typed models let code check every plan.

**Checked** 98 needs tests (file always matches the components' code), 7 plan-model tests.

---

## 2026-10-23 · Persistence, resume and one website per project

**What** (a0b55a6) Runs saved in PostgreSQL every step (LangGraph `AsyncPostgresSaver`); a run cut off
by a crash or outage is "paused" and continues from its last step (`POST .../resume`); cancel; start-up
repair of stuck requests; one project = one website (409 `website_in_progress`, Start-over dialog);
migration 0006 → **D-197 – D-200**. Supabase session pooler with a reset password; psycopg needs a
SelectorEventLoop on Windows.

**Why** A crash test lost a run and let a second browser start a competing website in the same project.

**Report** `D:/FYP/reports/FORGE persistence plan.pdf`.

---

## 2026-10-21 · Code audit fixes

**What** (11f0d19) The visitor's real address reaches the backend; a failed new request is saved as
failed and not counted against limits; input fixes → **D-195, D-196**.

---

## 2026-10-20 · Cost and abuse limits

**What** (7b00488) Rate limits as PostgreSQL counters: model-spending limits per user and per app,
sign-up and forgot-password limits, lockout per address, size limits, daily email cap → **D-189 – D-194**.

---

## 2026-10-19 · Email verification and password reset

**What** (8c8b653) Verification and reset links by email over SMTP; unverified users can sign in but
not create projects or run requests → **D-185 – D-188**.

---

## 2026-10-17 · Clarification Agent, theming, accounts and projects

**What**
- FORGE-1 codebase with the Clarification Agent (design v6): detector-first slots, questions, brief,
  code checks, confirmation screen, acceptance tests (e06c38d) → **D-101 – D-146**.
- Clarification screen as the frontend's main page (50d2c52) → **D-147**; review-note fixes (1623a2a)
  → **D-148, D-149**; greetings and off-topic messages handled before clarification (9c998ad) →
  **D-150 – D-154**.
- Themes from parameters with guaranteed WCAG contrast (02b6fff) → **D-155 – D-162**; colours from a
  logo, screenshot or a website the user likes (123d58f) → **D-163 – D-171**.
- Users and projects with a 3-project limit on Supabase (0e4faa6) → **D-172 – D-175**; JWT sign-in with
  refresh rotation (ca0b25e) → **D-176 – D-178**; requests belong to projects (0698e08) → **D-179, D-180**;
  sign-in, register and project screens (f2edf45) → **D-181 – D-183**; model calls on Vertex AI credits
  (7fb6569) → **D-184**.

**Design** `D:/FYP/FORGE-DOCUMENTS/FORGE_Clarification_Agent_Plan_v6.md` (+ PDF); implementation
notes in `FORGE-DOCUMENTS/Implementation details - 01/02`.

---

## 2026-10-16 · Foundations and the v6 design

**What** One `.env`, package imports, own venv with pinned requirements, CORS from settings, no human
escalation, research kept outside the codebase → **D-001 – D-008**. Clarification Agent v6 designed
(16 flaws of v5 fixed).

## 2026-12-11 — acceptance: 12/12 with every switch on (D-471 to D-476)

Ran the 12 unusual requests end to end (chat, plan, build, integration, live form check) on a local Postgres with all
five switches on, including `FORGE_ASYNC_STEPS`. Three full runs and two reruns; each failure was fixed in code with a
test: code-decided refusals (D-471), the Windows date format (D-472), the runner (D-473), the availability route check,
gate reasons and duplicate custom parts (D-474), one-page sites and de-duplicated form schemas (D-475), optional fields,
links to missing pages, real row ids in the backend gate and an order's own `items` field (D-476). Report:
`docs/eval-runs/acceptance-2026-12-11-final.md`. Average cost per site $0.013. Open: planning time (median 33.5 s),
model requests per owner message (3.7), and the cost of the Sonnet fallback.

## 2026-12-25 — the Final project plan: the agentic pipeline (D-477 to D-484)

Branch `feat/final-plan`. Built the plan's six-role pipeline as `agents/agentic/` on LangGraph and the existing gateway
(D-477): golden Vite template and sandboxes (D-478), the program Gate, edit engine and loop detection (D-479), QA with
Playwright, axe and a vision judge plus a fresh-context Reviewer (D-480), the full run log in JSONL and in the new
`run_events` table, with per-run configs that pin models (D-481), the API route with a build queue (D-482), the
evaluation harness with 20 + 10 tasks and held-out tests (D-483), and the Phase 2 program checks, the static ones
inside the Gate (D-484). Server files in `infra/`, `NOTICE`, and a CI workflow.

Not done, and why: no full evaluation run yet (at first the OpenRouter key had expired and Google AI Studio timed
out often); Docker Desktop did not come up on the development machine, so `DockerSandbox`, the template's
Dockerfile, `infra/` and the database tests (the new migration 0015 included) have not been run; no per-project
database for Phase 2; no studio page, publish step, or pauses over the API for this flow. Details and the plan-to-code
map: `agents/agentic/README.md`.


First real builds (2026-12-25, OpenRouter key renewed): the bakery site built end to end in 112 s for $0.009, and
showed the review-fix problem fixed in D-485. Small evaluation, 3 tasks (bakery, todo, academy-ur), held-out tests:
full 3/3 built, all tests pass, 0 serious axe findings, $0.0058 and 70 s per task; single-agent 3/3 built, all tests
pass, 0.33 serious axe findings per task, $0.0032 and 42 s per task. Three tasks is too few to compare the two;
the results are in `eval/results/`. The full 20-task run and Lighthouse are still to do.

Full frontend evaluation (2026-12-25, `eval/results/20261225-151140/`, 20 tasks, held-out tests, one pinned model per
role, one build per task and config):

| config | built | all tests pass | test pass rate | serious axe findings per task | cost per task | seconds per task |
|---|---|---|---|---|---|---|
| single-agent | 20/20 | 16/20 | 0.85 | 1.05 | $0.0036 | 46 |
| full | 20/20 | 20/20 | 1.00 | 0.10 | $0.0112 | 155 |

The four single-agent misses (tip, blog, gallery, quiz) are exact-wording or link-name misses against the held-out
tests. One build per cell, so no variance estimate; Lighthouse and the 10 backend tasks were not run.
