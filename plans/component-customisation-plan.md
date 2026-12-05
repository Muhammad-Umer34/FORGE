# Component customisation plan (read-only research, 2026-12-05)

Muhammad's idea: when a customer's requirement needs only a *slight change* to a component we already have (a size
picker on the menu card, a different hero layout), FORGE should keep that component and let an agent edit a copy of its
code, instead of refusing, ignoring the request, or throwing the component away for a whole model-written custom part.
This plan says what is rigid now, how that limits customers, how to fix it, what it costs, the risks, and what is
realistic before the demo on 2026-12-08 (a Tuesday on the calendar; please confirm the date). Nothing in the code has been changed; this file is the only change.

How sure I am: sections 1 and 3 come from reading the code (files named). Section 4 prices come from `agents/gateway.py`
(`PRICES`, checked 2026-11-27 / 2026-12-05) and from outside sources listed at the end. **The repository has no measured
cost per custom-part call** (the eval baseline `docs/eval-runs/builder01_first_baseline.json` records 3 custom parts
written, 0 fix rounds, but a build cost of $0.0016 average that does not count them). So the custom-part cost below is
my estimate from token counts; the first thing to do is read the real numbers from the `llm_calls` table (D-272).

---

## 1. What is rigid now

### 1.1 How a component is chosen and used today

1. **The library.** 49 React files in `components/` (Hero, MenuCatalogGrid, PricingTable, Footer...), 8,889 lines in total.
   They are the same files for every site; they are copied into each generated site by the compiler.
2. **The catalogue** (`components/components_catalog.json`, read through `agents/catalogue.py`): for each component a
   description, keywords, user phrases ("customers should be able to book"), pages, what content and data it needs,
   and "not for" hints. Retrieval (`agents/retrieval/`, `components/component_embeddings.json`) picks candidates from the
   customer's words.
3. **The needs file** (`components/component_needs.json`, built by `components/build_component_needs.py`): for each
   component the file name, the props interface name, and every prop as a *need* with a kind (copy, fact, list, image,
   setting, live, code) and limits. Example: Hero's `variant` is a "setting" with four allowed values.
4. **Planning** (`agents/planning/`): the planner (a model) chooses components, fills settings (only values a component
   allows: "settings: only inputs of kind setting that the component has, with a value it allows",
   `agents/planning/prompts.py`), and writes the texts. `agents/planning/checks.py` then verifies the plan.
5. **The compiler** (`agents/frontend_generator/compiler.py`, class `Site`): turns each planned section into JSX with
   the props the needs file lists, using the owner's data, sample values and texts. `LEFT_OUT` props
   (`logoUrl, className, canonicalUrl, children, shareUrl`) are never passed. Props are therefore a *closed list*.
6. **Layout variants** (D-224): only 12 of 49 components have a `variant` prop (found in `component_needs.json`), mostly
   2 to 4 values. Variants are *written by us in advance*; the planner can only choose between them.

So a component is **a fixed file with a fixed list of props and a fixed set of variants**. Anything outside that is
outside the menu.

### 1.2 What happens today when a request needs a small change to a component

There are exactly four outcomes, and none of them is "keep the component and change it":

| Outcome | Where | What the customer gets |
|---|---|---|
| **Ignored or reduced** | planner picks the nearest part; the unsupported list (`components/unsupported_capabilities.json`, `agents/clarification/brief.py`) records what is out of scope | The closest standard component, without the detail asked for. The customer may not notice until the preview. |
| **Refused** | clarification marks the request "unsupported" (payments are the clear case) | A line in the "not supported" list. |
| **Showcase** (D-224, at most 2 per site, `Limits.max_showcase_sections`) | `custom_writer.py`, kind `"showcase"` | The model **rewrites the whole section from scratch**, keeping only the library part's props type. The library file is shown as a style reference of up to 6,000 characters. If it fails the gate, the library part is the fallback. This is the closest thing to the idea, but it throws the library code away and writes a fresh file. |
| **Custom part** (D-228, at most 5 per site, `Limits.max_custom_features`) | `custom_writer.py`, kind `"custom"`; spec in `agents/state.py` `CustomComponentSpec` | A completely new component written by the model, for a feature the library lacks (calculator, stamp card). Props interface made by code from the spec's needs. |

Important: showcase and custom parts both **write a whole file**. Nothing patches an existing library file. That is the
gap Muhammad's idea fills.

### 1.3 The custom-part writer and its gate (what we can reuse)

- `agents/frontend_generator/custom_writer.py`: one model call per part, 3 parts at a time (`call_files_parallel`).
  Code fixes the file path, export name and props (`props_interface`) *before* the model writes anything; the system
  prompt (`SYSTEM`) lists allowed imports (react, next/link, lucide-react, `@/lib/utils`, the 9 `components/ui` parts),
  forbids raw colours, network calls, `next/image` and clickable `<div>`s; `accept()` refuses files outside the part's
  folder, a missing export, or forbidden API use (`FORBIDDEN_IN_MODEL_PARTS`, integration check I9); the import allow-list is
  enforced by `postprocess.fix_imports`, not by `accept()`.
- `agents/frontend_generator/postprocess.py`: code-side clean-ups and checks (colours, keyboard access).
- `agents/frontend_generator/gate.py` (D-230, D-241): type check + production build; "Did you mean" errors fixed by code
  (no model call); then up to 4 model fix rounds per part (`MAX_ROUNDS = 4`; a fix that does not lower the error count
  is thrown away); 2 rounds for code-check issues; then the part is **dropped and its fallback section shown**, so the
  rest of the site still builds; a failure no part caused stops the build as a FORGE bug.
- `agents/gateway.py`: tasks `frontend_custom` (Sonnet 5.5, effort high, 16,000 output cap) and `frontend_fix` (Sonnet
  5.5, effort medium); fallback model Opus 5.5; run cap `Limits.max_run_cost_usd = $1.00`, checked before each call;
  every call is logged to `llm_calls` (D-272/D-273).
- Files: model-written files are saved apart from code-made files ("model" vs "code" in `agents/file_store.py`), under
  `components/custom/<id>/<id>.tsx` (`custom_file()` in `agents/planning/assemble.py`).

This is a good safety net. The new feature needs a *different input to the model* (an existing file plus a change),
not a new safety net.

### 1.4 The other fixed places that touch component changes

- **The code-built form.** `site_template/components/DataForm.tsx` renders every form from a field list made by
  `agents/backend_generator/agent.py` (`form_specs`): one widget per field type (text, number, date, choice, list...).
  No size picker, no quantity per type, no two-step form. `components/OrderRequestForm.tsx` (406 lines) and
  `BookingForm.tsx` (374 lines) are the two biggest components.
- **The cart** (D-283, `site_template/lib/cart.ts`, `site_template/components/CartPanel.tsx`, uncommitted in the working
  tree): item, quantity, details. No size or extras on a line.
- **The business details form** (`agents/content_merge/form_handler.py`): fixed widgets and checks.
- **Limits** (`agents/state.py`, class `Limits`): 5 custom features, 2 showcase sections, 3 custom record types, 15
  data edits, $1 per run.

---

## 2. How this limits customers: ten examples

For each: what the customer asks, what FORGE does today, and what customisation would do. "Data" means the stored
records (tables, fields); those stay under the data designer (section 3.6), never the component agent.

**These ten are only examples.** Customers will ask for changes we did not think of, so the design must not depend on this
list: no per-example code, no list of allowed changes. The planner describes any change in one free sentence; the agent
and the gates handle it the same way. What limits a request is not its topic but the guards: it must be a display or
behaviour change inside one component (size guard), it must pass the type check, build and import rules, and anything that
needs new stored data goes through the data lane. A request that fails these becomes a custom part or is reduced to the
standard component, never a silent failure.

1. **Size picker on a menu card** (small/medium/large with different prices). Today: `MenuCatalogGrid` shows one price
   per item; the planner cannot add a size. Likely outcome: ignored, or "ask in notes". Customisation: patch the card to
   show a size choice and a changing price; sizes come as an extra optional prop; the chosen size travels to the cart
   line (needs the `chosen_option` field that the orders recipe already has).
2. **Hero with a background video.** Today: `Hero` variants are centred/split/full-bleed/editorial, image only. A
   `VideoSection` exists but is a separate section. Customisation: patch Hero full-bleed to play a muted looping video
   when a `videoUrl` prop is given (owner uploads a short clip).
3. **Pricing table with a monthly/yearly toggle.** Today: `PricingTable` (242 lines) shows one set of prices.
   Customisation: add a toggle and a second price per plan; pure front-end change, no data change.
4. **Footer without the newsletter box.** Today: Footer has fixed parts (`agents/planning/fixed.py`); the newsletter
   block can only be dropped if a setting exists. Customisation: remove the block in the site's copy.
5. **Gallery with categories.** Today: `ImageGallery` / `GalleryCarousel` show one flat list. Customisation: add a
   category filter bar from a `category` field on each image.
6. **Order cards with extras (add cheese, no onions).** Today: order flow is items + quantity + details only
   (`OrderRequestForm.tsx`, cart D-283). Customisation: per-line extras list on the card; needs a text field on the order
   line (`chosen_option`) and the cart to carry it, so partly a data/cart change.
7. **Navbar with a language switch.** Today: `Navbar` is a fixed layout part; the site has one language. Customisation
   can add the *switch UI*, but the translated text needs the planner to write two sets of texts; real bilingual layout
   (right-to-left) is high effort. Only the switch is a component job.
8. **Business hours with split shifts (10-2 and 5-10).** Today: `BusinessHours.tsx` and the details form take one
   opening/closing pair per day (`form_handler._hours`). Customisation: component can *show* two ranges; **storing** them
   is a code change in the form handler and `DEFAULT_HOURS`, so this one needs both.
9. **Testimonials with a star-rating filter.** Today: `Testimonials` has 3 variants (cards, spotlight, list), no filter.
   Customisation: add rating buttons. Small, safe.
10. **Team grid with a branch filter** (two salons). Today: no branch concept anywhere. Customisation of the grid is
    easy; the *branch* must exist in the data (an extra field on staff), so again data first, component second.

The pattern (an illustration from these ten only, to be measured on the unplanned-request set in 3.7): **about half are pure display changes (2, 3, 4, 5, 9) that a component patch fully solves; the rest
(1, 6, 8, 10 and the translated text of 7) also need a data or form change.** A component patch can never fix those alone,
which is why section 3 keeps data and components in separate lanes.

---

## 3. The fix: a "customise component" step

Words used below: **patch** = a list of "find this exact text, replace it with that"; **anchor** = an existing line the
patch finds; **base hash** = a fingerprint of the library file, so we notice when it changes; **fallback** = the standard
part shown instead. *(Glossary added after review by Opus 5.5.)*

### 3.1 The idea in one paragraph

A fifth outcome next to ignore / refuse / showcase / custom part: **customise**. The planner marks a section as "variant
of component X with change Y". Code makes a *per-site copy* of X's source file. An agent returns a **patch** to that copy.
Code applies the patch and runs the same gates as today (type check, build, import rules, keyboard and colour checks).
If anything fails after the allowed rounds, the site uses the **untouched library component**, so the customer still
gets a working site with the standard part. The shared library is never edited.

"Agents propose, code verifies" (the principle in `plans/agent-flexibility-plan.md`) applies unchanged.

### 3.2 How it differs from a full custom part and a showcase

| | Library component | **Customised** (new) | Showcase (D-224) | Custom part (D-228) |
|---|---|---|---|---|
| Starts from | the library file | **a copy of the library file** | a blank file | a blank file |
| Model writes | nothing | **a patch (changed lines only)** | the whole file | the whole file |
| Props | fixed list | **library props + a few optional extra props declared by the plan** | same as library | made from the spec |
| If it fails | n/a | **untouched library component** | library component | a plain call-to-action section |
| Limit per site | unlimited | proposed 3 (own counter) | 2 | 5 |
| Typical output size | 0 | ~1,000 to 2,500 tokens | ~3,500 to 4,500 | ~3,500 to 4,500 |

### 3.3 Steps, in order

1. **Clarification / planner** (`agents/planning/prompts.py`, `schemas.py`, `agents/state.py` `PlannedComponent`): add an
   optional field, like `showcase`, for example `customise: {change: "one sentence", reason, extra_props: [...]}`. The
   planner is told: "use this only when the library part is right but a specific, small change is needed; if the change
   is bigger than about a third of the component, use a custom part instead". `extra_props` are needs in the same
   vocabulary as custom specs (name, type, kind), so code can generate their TypeScript type and fill sample values with
   the existing `Site.props` machinery. Check 19 in `checks.py` gets a sibling: at most N customised sections.
2. **Code prepares the job** (new function next to `parts_to_write` in `custom_writer.py`, kind `"variant"`). Code edits the
   copy *before* the model sees it, so the model's anchors match what is really in the file:
   - take the base file text from the library (`components/<File>.tsx`) and turn it into LF line endings; hash that text
     (sha256) and record the hash in the plan;
   - rename exactly one `export function <Name>` to `<Name>Variant` (refuse if there are 0 or 2+ matches);
   - append the extra props, each as `name?: type`, inside the existing `export interface <Name>Props {` (so there is no
     intersection type, and every extra prop is optional);
   - target path `custom_file(f"variant-{section_id}")`, like showcase: the same component can appear twice on a site, and
     files are already stored per site, so the site id is not needed in the name;
   - the brief: this prepared text, the change sentence, the same design direction line and allowed-imports list as
     `SYSTEM` today. `needs_of()` must also append `section.customise.extra_props`, otherwise `Site.props()` never passes them.
3. **The agent returns a patch**, in a format code can apply exactly: a list of search/replace blocks
   (`<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE`), each `SEARCH` text copied from the file (the same exact-match idea
   as Anthropic's text-editor `str_replace`, see sources). Applier rules (from the Opus 5.5 review):
   - blocks are applied in order on the LF text; each SEARCH must match **exactly once** in the current text (0 or 2+ matches
     means refused, and the reply names the block);
   - exact match only: no whitespace-tolerant matching; tabs, indentation, quotes and unicode are copied byte for byte; one
     trailing newline is stripped from both SEARCH and REPLACE;
   - refused: an empty SEARCH, a one-line SEARCH that is only `}`, `)` or `</div>` (not a real anchor), and overlapping blocks
     (a later SEARCH that only matches inside an earlier REPLACE);
   - a JSX comment is a valid anchor; to add at the end of the file, anchor on the last line;
   - all-or-nothing: if any block fails, the copy is unchanged and it counts as a failed round;
   - **no whole-file replies**: a change that cannot be written as blocks falls back to the library part.
   *Adding code between existing lines* (the usual case, e.g. a size picker above the price): the SEARCH text is a unique
   existing line used as an anchor, and the REPLACE text is that same line plus the new lines before or after it, so
   nothing is deleted. If an anchor is not unique, the patch is refused and the agent is told to add a neighbouring line.
   Later option: code-placed markers such as `{/* FORGE:after-price */}` in the most-customised components.
4. **Code writes the copy** (the prepared base with the patch applied, written as LF) into the site under the variant path.
   The page imports it in place of the library part (the compiler already does this for written parts through `modules`:
   `compile_with(written)` in `agent.py`). **One compiler change is needed:** in `compiler.py` `Site.render()` the line
   `if section.section_id in self.lists and not part:` means a model-written part never goes through `_listed()`, so it
   would get no live owner rows, no categories and no cart key (a `MenuCatalogGrid` variant would show sample items and break
   the cart). A part of kind `variant` must still go through `_listed()`; showcase and custom parts keep today's behaviour.
5. **Gates** (all reused): `accept()` (path, export), `postprocess()` (colours, keyboard, imports), type check and build
   through `run_gate()`. Additions:
   - **size guard**, defined exactly: (lines added + lines removed, by `difflib`) / base line count above 0.4, or more than
     150 added lines, means rejected and logged as `too_big` (pure insertions would otherwise escape a "% changed" rule).
     It is checked on every fix round, not only the first reply;
   - **imports**: for a variant, the allowed imports are `postprocess.ALLOWED` **plus the imports already in the base
     file**. Without this, an unchanged `MenuCatalogGrid` (imports `@/lib/cart`) or `Footer` (imports
     `@/components/SocialLinksBar`) would be refused and burn fix rounds. A new import outside that set is an issue;
   - **security scan on the added lines only** (the REPLACE text minus its SEARCH; library files already contain `https://`
     links, so a whole-file scan would refuse the base): `dangerouslySetInnerHTML`, `eval(`, `new Function`, `import(`,
     `require(`, `<script`, `<iframe`, `http(s)://` in `src`/`href`, `window.location =`, `document.cookie`,
     `localStorage`/`sessionStorage`, `postMessage`. Any hit refuses the patch. The same rule should also be added for
     custom and showcase parts, which today only have `FORBIDDEN_IN_MODEL_PARTS`;
   - **props contract check**: every line of the base props interface must still be present in the result; new props must be
     optional. (The type check of the page catches most breaks; this text check can wait until after the demo.)
6. **Fallback**: after 2 fix rounds (not the 4 of custom parts; `MAX_ROUNDS` is a module constant today, so `Part` needs a
   `max_rounds` field that `run_gate` reads, and `drop()` should say "the standard part" instead of "a plain section" for
   variants) or a budget refusal, the part is dropped and the
   page uses the library component exactly as if nothing had been asked. The progress line says so, and the plan review
   shows "standard part used" so the owner is not surprised.
7. **Optional smoke test (after the demo)**: render the page headless with the sample props and fail on console errors or
   an empty body. Chromium and Playwright are already available in dev environments; the repo's `build_worker` does type
   check and build only, so this is new work.

### 3.4 Naming, storage and later edits

- **Naming**: `components/custom/variant-<section-id>/...` in the generated site; export `<Name>Variant`. The plan
  keeps `base_component_id`, `base_hash`, the change sentence and the patch text, so the variant can be rebuilt.
- **Storage**: written as model files ("model" kind in `file_store`), like custom parts, so the studio already shows
  which files a model wrote. Store the patch next to the result: a patch is tiny and is the best thing to show an
  examiner.
- **The library changes later**: the base hash tells us. If a library file changes, an old site keeps its frozen copy
  (it still builds); a rebuild of that site re-runs the patch against the new base, and if the patch no longer applies the
  step runs again (a normal round) or falls back to the library part.
- **Owner edits later** (change the menu, the prices, the opening hours in the studio): these change *data*, which
  reaches the component through props and the database as before. The variant has the same props as the library part
  plus optional extras, so owner data keeps working. Changing the *requirement* ("also add extras") is a new request:
  re-run the customise step on the base file, not on the old copy, so patches do not pile up.

### 3.5 Reusing customisations across sites ("learned variants")

Once a variant has passed all gates, it could be stored as an approved variant of its base: key = (base component id,
base hash, normalised change sentence). A later site with the same change reuses the file and **no model call**.
Rules so the library does not rot: only variants that passed the type check, build and the code checks; a human (Umar or
Muhammad) approves each one before it enters the reusable set; the key includes the base hash so a library update
invalidates it; props contract must match. This is a good "future work" paragraph for the FYP report and a real cost saver,
but it should come **after** the demo (needs a store, an approval screen, and enough variants to match).

### 3.6 Data and components stay in separate lanes

A component patch may only change *how things look and behave in the browser*. It may not invent a table, a field or an
API call (the writer prompt already forbids fetch, `/api/` and `process.env`, and `accept()` enforces it). When a change
needs new data (sizes, extras, branches, split shifts):
1. the data designer adds the field as an `extra_field` (`design_data`, `agents/planning/data_edits.py`), checked by
   `check_plan` and the server's own validation as today;
2. the component receives it as an *extra prop* declared by the plan;
3. sending it to the server stays in `DataForm.tsx` / the cart, which are code.

So examples 1, 6, 8, 10 become "data change by the data lane + display change by the component lane", and the owner's
tables are never touched by the component agent.

---

### 3.7 Design rule: no whitelist of customisations

The ten examples in section 2 are only examples. Users may ask for any other change, so:
- **The planner writes the requested change as free text** (one sentence). There is no list or enum of allowed changes.
- **The agent works from the real file**, not from a template of known changes.
- **No code names specific changes.** No `if change == "size picker"`; the only code is generic (job builder, patch
  applier, gates).
- **Routing is by size and need, not by topic:** a small change (under about 40% of lines) -> customise; over about 40%
  -> custom part; needs stored data -> data designer first, then the component gets the field as an extra prop.
- **Some requests also need the backend** (payments, real-time chat, anything that must save new data on the server). A
  component patch cannot do these. FORGE must say so clearly in the plan review instead of faking it with a button that
  does nothing.
- **The test set must include unplanned requests**, not only the ten above: for example a dark-mode toggle, a "sold out"
  ribbon on a product, a countdown to a sale, a WhatsApp button per product. Track the **share of requests that pass the
  gates unchanged** (first patch applies, builds, no fix round) and the share that fall back; that number is the honest
  measure of flexibility for the report.

---

## 4. Cost

### 4.1 Prices used (per million tokens, `agents/gateway.py` `PRICES`)

| Model | Input | Output | Cache read | Cache write |
|---|---|---|---|---|
| Haiku 5.5 | $0.10 | $0.50 | 10% of input (`CACHE_READ_SHARE`) | 1.25x input |
| Sonnet 5.5 | $2.00 | $10.00 | 5% in our table; outside sources disagree (5% or 10%) | 1.25x (5-minute) |
| Opus 5.5 | $4.00 | $20.00 | 5% | 1.25x |
| Fable 5.2 | $8.00 | $40.00 | not in our table | n/a |

The outside search results confirmed $2 / $10 for Sonnet 5.5 and a batch price of half that, but **did not agree on the
cache-read rate and did not include an official Anthropic table for 5.5 cache prices**; verify on the pricing page before
quoting it in the report. Cache effects below are tiny either way, so the conclusions do not depend on it.

### 4.2 What a custom part costs today (estimated, not measured)

Sizes from the code: `SYSTEM` prompt about 900 tokens plus the allowed-imports list about 300; the brief (spec, props JSON
up to 3,000 characters, design line, and a reference library file of up to 6,000 characters) about 2,500 tokens. So
**input is about 3,700 tokens = $0.007**. Output is a new file of up to 250 lines, about 3,500 to 4,500 tokens, plus
"high" effort thinking, which counts as output (gateway cap 16,000 including thinking). Assume 7,000 to 12,000 output
tokens: **$0.07 to $0.12** for the first write. Typical fix rounds add about $0.02 to $0.04 each. The worklog's "$0.03 per
whole build" is the *planning* cost (8 calls); custom parts are on top, and are the most expensive single calls in a build.
Rough: **a custom part costs $0.08 to $0.15 including one fix round.**

### 4.3 What a customisation would cost (estimated)

Whole-file rewrite of a 100 to 300 line component (the library files are 3,000 to 3,500 tokens for the big ones;
`MenuCatalogGrid` is 11 KB, about 3,200 tokens):
- input: system 1,200 + base file 3,200 + brief 600 = **5,000 tokens = $0.010** (Sonnet);
- output, rewrite: about 3,500 tokens file + 3,000 thinking = **6,500 tokens = $0.065**;
- output, patch: a 30 to 60 line change is about 700 to 1,200 tokens + 1,500 thinking = **2,500 tokens = $0.025**.

So a patch is about **$0.035 per call versus $0.075 for a rewrite**: roughly **half**, and it also makes the result easier
to review and keeps the rest of the component identical (less drift, fewer new bugs). A fix round for a patch costs about
$0.015 to $0.025 **only if** the fix round also asks for a patch. Today `gate._fix_prompt` says "Return every file of the part,
whole" and `ask_fix` uses the custom-part prompt, so an unchanged gate would make a variant fix round cost about a rewrite
(roughly $0.07). The plan therefore adds a variant-specific fix prompt that asks for SEARCH/REPLACE blocks against the
current copy. If that is not done, use $0.07 per fix round (corrected worst case below).

**Cheaper model first (after the demo).** Haiku 5.5 is 20x cheaper per token ($0.10 / $0.50). A 5,000-token input and 2,500-token output is
**about $0.002**. The idea: try Haiku with effort low for the patch; if the patch does not apply, fails the type check or
the size guard, retry once on Sonnet 5.5; use Opus only through the existing fallback (`CLAUDE_FALLBACK_MODEL`). This is
a guess that has to be measured: simple changes (hide a block, add a filter bar) probably succeed on Haiku; interactive
ones (size price logic) may not. The gateway has no per-call model escalation today, only `_TASK_FALLBACK`, so "Haiku first, Sonnet on retry" is new
work. **Before the demo: Sonnet only.** Add a `frontend_variant` task to `CLAUDE_TASKS` (output cap 8,000, because thinking
counts as output), `OPENROUTER_TASKS`, `_TASK_FALLBACK` and `AGENT_OF_TASK` so the model is an `.env` line; fix rounds use
the existing `frontend_fix` task (Sonnet).

**Prompt caching.** The system prompt and the allowed-imports list are the same for every call and every site, but at
about 1,200 tokens they cost $0.0024 uncached on Sonnet, so caching saves under a quarter of a cent per call. Anthropic
notes a minimum cacheable length per model (outside sources say 512 tokens for Sonnet 5.5, unconfirmed). Gateway caching
is already on (D-258). Not worth any extra work; the real saving is **output tokens**, which caching does not touch.

### 4.4 Limits per build

- Max **3 customised sections** per site (own counter in `Limits`, next to `max_showcase_sections`); they count toward
  total model-written parts so the sum with showcase and custom parts stays small (suggest at most 6 model-touched
  sections).
- Max **2 fix rounds** per variant (custom parts have 4); after that, library part. (Retry on a stronger model: after the demo.)
- Output token cap per patch call, e.g. 8,000 including thinking (a patch needing more is "too big", falls back, and is logged as such).
- The existing **$1.00 run cap** (`max_run_cost_usd`) and the running-total check before each call stay as the hard ceiling.
- Reserve in the budget: planning is about $0.04 to $0.10; custom parts the rest.

### 4.5 Cost table for three scenarios (all per build, estimates)

The planning figures ($0.04 to $0.10) come from the worklog and are not measured here. The Haiku rows apply after the
demo; **before it (Sonnet only) scenario A is about $0.08 and scenario B about $0.18.**

| Scenario | What the build contains | Planning (existing) | Customisation calls | Fix rounds | Total model cost |
|---|---|---|---|---|---|
| **A. One small patch** (size picker on the menu) | 1 variant, Haiku succeeds | $0.04 | 1 x $0.002 | 0 | **about $0.04** |
| **B. Three patches, mixed** (pricing toggle, gallery filter, footer change) | 3 variants: two on Haiku, one retried on Sonnet | $0.05 | 2 x $0.002 + $0.002 + $0.035 | 1 x $0.02 | **about $0.11** |
| **C. Worst case** (5 model-touched sections: 3 variants + 1 showcase + 1 custom part, every variant on Sonnet with 2 fix rounds) | 3 x ($0.035 + 2 x $0.02) = $0.225; showcase $0.10; custom $0.12 | $0.10 | see left | see left | **about $0.55** with patch-style fix rounds; **about $0.85** if fix rounds stay whole-file (close to the $1 cap) |

Compare today's baseline: the same three-patch request done as three custom parts costs about 3 x $0.12 = **$0.36** and
may hit the 5-part limit sooner. Time matters as much as money: every build or retry of the production build is minutes
(a full build is "several minutes", agent-flexibility plan), so **the real limit on variants is build time, not dollars**.

---

## 5. Risks and guards

| Risk | Guard |
|---|---|
| Generated code is unsafe (network calls, eval, reading env) | Same `accept()` and `FORBIDDEN_IN_MODEL_PARTS` check (fetch, `/api/`, `process.env`, XHR, axios only); imports limited to the allowed list plus the base file's own; `postprocess()` checks; integration check I9 stays. Add the added-lines security scan of section 3.3 step 5. |
| Breaks the props contract, so the page stops compiling | Props interface fixed by code; extras optional; page type-check; size guard; fallback to the library part. |
| Patch does not apply (the model copies text wrongly) | Exact-match apply; failure counts as a round; last-chance whole-file reply; then fallback. |
| Drift from the library (the copy ages) | Base hash stored; frozen copy per site; re-run on rebuild; variants never write back to `components/`. |
| Unpredictable output (same request, different result) | Patch format keeps most of the file identical; same plan -> same props; learned variants (later) make repeat requests deterministic. |
| Visual breakage that builds fine (overflows, unreadable) | Design-token rule (no raw colours) already in `SYSTEM`; keyboard check; add the headless render smoke test after the demo; owner sees the preview before launch. |
| Owner data or tables affected | They cannot be: component lane has no API or table access; data changes go through `design_data` and `check_plan` (section 3.6). The server's validation is unchanged. |
| Cost creep | Per-build counters, output cap, Haiku first, $1 cap, `llm_calls` rows per task (`frontend_variant`) so the cost per variant is measurable and reportable. |
| Harder to explain in the FYP report | Explainable in three sentences: "the planner may *propose* a small change to a library part; an agent writes only the changed lines into a per-site copy; code applies and checks it, and if any check fails the standard part is used." Name the gates in the report, and show the patch and the fallback in the demo. |
| Over-promising ("any change is possible") | The size guard and the limits are visible: big changes become custom parts, payments and real-time features stay refused. |

---

## 6. Day by day

Today is Saturday 2026-12-05. The demo date is 2026-12-08, which is a **Tuesday** on the calendar (please confirm). Saturday to
Monday are build days and Tuesday morning is the freeze. **Before Day 1, commit the uncommitted cart work** (D-283: `cart.ts`,
`CartPanel.tsx`), because `MenuCatalogGrid` now depends on it.

**Day 1 (Sat 12-05): the contract, no model needed.**
- Add the `customise` field to the plan schema and `PlannedComponent` (state.py, planning schemas) and `max_variant_sections`
  to `Limits`; add a plan check beside check 19.
- Write the job builder (LF text, hash, export rename, extra props inside the interface, target path), the applier with the
  rules of 3.3 step 3, and the `render()` change (`variant` still goes through `_listed()`), in `custom_writer.py` or a new
  `variant_writer.py`; give `Part` a `max_rounds` field.
- Offline tests (no model), `tests/test_variant_patch.py`: `test_apply_exact_block`, `test_refuse_no_match`,
  `test_refuse_duplicate_anchor`, `test_refuse_overlapping_blocks`, `test_crlf_base_normalised`,
  `test_tabs_and_unicode_exact`, `test_jsx_comment_anchor`, `test_append_at_eof`, `test_all_or_nothing`,
  `test_size_guard_rejects_large_insert`, `test_export_renamed_once`, `test_export_rename_refuses_ambiguous`,
  `test_extra_props_inserted_optional`, `test_base_props_kept`, `test_base_imports_allowed_new_import_flagged`,
  `test_added_lines_security_scan`, `test_base_hash_lf`.
  In `tests/test_frontend_compiler.py`: `test_variant_keeps_live_list_and_cart_key`, `test_variant_extra_props_passed`,
  `test_variant_dropped_uses_library_part`. In the planning checks test: `test_max_variant_sections`. Gate tests:
  `test_variant_max_rounds_two`, `test_variant_fix_round_is_patch`.
- Done when: a hand-written patch of `MenuCatalogGrid` produces a site that type-checks and builds, with live rows and the
  cart still working.

**Day 2 (Sun 12-06): the model step and the gate.**
- Write the prompt (the existing `SYSTEM` rules + "return only search/replace blocks") and the variant fix prompt; add the
  `frontend_variant` task to the gateway (Sonnet only), reusing `run_gate()` with 2 rounds for variants.
- Planner prompt line and 3 examples ("small change only"); plan check for the limit.
- Live runs (a few cents each): size picker on the menu, pricing toggle, hero video. Record cost per call from `llm_calls`
  and fill the real numbers into this plan's table. Done when: 3 of 3 build, and one deliberately broken patch falls back.
  Not yet checked: whether a data-lane extra field (e.g. size) reaches list items (`column_map`/`list_input`); if it does
  not, the size picker's display half cannot work and the example should be swapped for the pricing toggle.

**Day 3 (Mon 12-07): the unplanned-request test set** from 3.7 (dark-mode toggle, sold-out ribbon, sale countdown, per-product
WhatsApp button), record the share that pass the gates unchanged, fix what is cheap.

**Day 4 (Tue 12-08, morning): freeze and show.**
- Studio plan-review text ("standard part used / customised: <change>"), a worklog and decision-log entry, a known-issue
  for what is out of scope. Run the full test suite. No new features after midday.

**Cut list for the demo.** Keep: applier, job builder, `render()` fix, Sonnet only, 2 fix rounds, the patch test set.
Defer: Haiku routing, the props-contract text check (rely on the type check), plan-review wording.

**Realistic before the demo:** items 3, 4, 5, 9 of section 2 (pure display changes) and the size picker's *display half*
(the data half goes through the existing extra-fields path). **Not before the demo:** learned/approved variants, the
headless render smoke test, split-shift hours storage (generated SQL, KI-48), bilingual layout, branches in data.
**After the demo:** the approved-variant library, smoke test, owner-side "adjust this section" button, cost dashboard line
for variants.

---

## 7. Comparison

| | **Customise by agent** (this plan) | **More catalogue components** | **Full custom parts** (today) |
|---|---|---|---|
| Fits "slight change" | **Best**: keeps 90% of a tested file | Only the changes we guessed in advance | Overkill: writes everything again |
| Cost per use | $0.002 to $0.04 | $0 at runtime, hours of our work each | $0.08 to $0.15 |
| Predictability | Medium (patch is small, checked) | **Highest** (we wrote it) | Lowest |
| Safety | Same gates; fallback = original part | **Safest**, no model code | Same gates; fallback = plain section |
| Coverage of odd requests | Wide for display changes | Narrow, grows slowly (49 parts after months) | Widest, but only 5 per site |
| Effort before the demo | 2 to 2.5 days (above) | 1 day per component or variant | Already built |
| Report story | Strong: "agents propose, code verifies" with a visible patch | Plain | Already told |

Recommendation: build the customise step as a **narrow, capped feature** (3 per site, display changes only, library part as
fallback), keep custom parts for new features, and keep adding catalogue variants for changes customers ask for often (the
approved-variant library in 3.5 is exactly how a common patch becomes a normal catalogue option).

---

## Sources and what I could not confirm

- Prices and cache behaviour: `agents/gateway.py` (`PRICES`, `CACHE_READ_SHARE`, `CACHE_WRITE_SHARE`, checked 2026-11-27 and
  2026-12-05) and a web search on 2026-12-05 for Sonnet 5.5: [Anthropic pricing docs](https://platform.claude.com/docs/en/about-claude/pricing.md),
  [eesel.ai Sonnet 5.5 pricing](https://www.eesel.ai/blog/claude-sonnet-5-5-pricing),
  [apidog Sonnet 5.5 pricing](https://apidog.com/blog/claude-sonnet-5-5-pricing/),
  [SSD Nodes Sonnet 5.5 price](https://www.ssdnodes.com/learn/claude-sonnet-5-5-price-and-uses). Result: $2 / $10 and a
  batch price of half agree across sources; the cache-read rate was reported as both $0.10 and $0.20 per million, so it is
  unconfirmed. I did not look up Fable 5.2, Opus 5.5 or Haiku 5.5 outside the repo's own table.
- Edit format: [Anthropic text editor tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/text-editor-tool):
  `str_replace` needs an exact match. The search found **no official guidance comparing output cost of a patch against a
  full rewrite**; "a patch emits fewer tokens" is my arithmetic from file sizes, and "Haiku can do small patches" is an
  untested assumption.
- Not measured: the real cost, tokens and success rate of today's custom parts (read them from `llm_calls`, D-272); build
  time per retry; whether the planner today puts a small-change request into "ignored" or "showcase" (I read the planner
  prompt, `custom_writer.py`, `gate.py`, `agent.py`, `catalogue.py`, `Limits` and component props, but did not run a live
  request).

---

## Changelog: review by Opus 5.5 (2026-12-05)

Reviewed by Opus 5.5 against the code. Accepted and applied:
1. **Dates**: 2026-12-08 is a Tuesday; day plan rewritten, cart work to be committed first (section 6). Reviewed by Opus 5.5.
2. **Live lists and cart**: `render()` change so a variant keeps owner rows and the cart key (3.3 step 4, test added). Reviewed by Opus 5.5.
3. **Imports**: base file's own imports are allowed for a variant (3.3 step 5). Reviewed by Opus 5.5.
4. **Line endings**: normalise to LF before hashing, showing and applying (3.3 step 2). Reviewed by Opus 5.5. *Note: I checked and all 49 library files are LF in this checkout, so the CRLF failure was not reproduced here; the rule stays as cheap protection for a Windows checkout with `autocrlf`.*
5. **Applier rules** (exact once, no fuzzy match, refused anchors, overlaps, all-or-nothing) and **no whole-file replies** (3.3 step 3). Reviewed by Opus 5.5.
6. **Fix rounds cost**: today's gate asks for whole files; added a variant fix prompt, corrected worst case to about $0.85 if not done (4.3, 4.5). Reviewed by Opus 5.5.
7. **`max_rounds` per part** and wording of `drop()` (3.3 step 6). Reviewed by Opus 5.5.
8. **Props and export rename** done by code before the model sees the file; `needs_of()` passes extra props (3.3 step 2). Reviewed by Opus 5.5.
9. **Path by section id**, not site and component id (3.3 step 2, 3.4). Reviewed by Opus 5.5.
10. **Size guard defined** with `difflib` and a 150-added-line cap (3.3 step 5). Reviewed by Opus 5.5.
11. **Security scan on added lines only**, also proposed for custom and showcase parts (3.3 step 5, section 5). Reviewed by Opus 5.5.
12. **Gateway**: no per-call model escalation today; Sonnet only before the demo, Haiku first after (4.3, 4.4, section 6). Reviewed by Opus 5.5.
13. **Nice-to-haves**: planning cost marked "from worklog, unmeasured"; `accept()` wording corrected; "about half" marked as an illustration; glossary added; demo cut list added; full list of test names added (section 6). Reviewed by Opus 5.5.

Not accepted as written: none rejected. One item is open rather than accepted: the reviewer did not check whether a data-lane extra field reaches list items (`column_map`/`list_input`); the plan marks it as a Day 2 check.
