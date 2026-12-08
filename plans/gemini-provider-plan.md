# Gemini provider and cost tracking plan

## REVISION 2026-12-08: Vertex AI with ADC (Muhammad's decision)

Your Cloud organization blocks API keys, so Gemini now goes through **Vertex AI with Application Default Credentials (ADC)**: your Google login on this PC, no key. Spend comes from your Cloud billing balance. This replaces the AI Studio free-tier route (that key allowed only 20 requests a day per model).

**What stays the same:** the models per agent (3.5 Flash-Lite for clarification; 4 Hydrogen for planning, plan fixes, custom parts and fixes; 3.8 Flash as fallback), and all Day 1 work already in the `gemini-provider` branch: the corrected price table, the 1 Jan 2027 price change, the cache price, the 180 s timeout.

**What I checked (Google Cloud pricing page, 2026-12-08):**
- Vertex prices on the **global** location equal the AI Studio prices: Hydrogen $1.50 / $7.50, 3.8 Flash $0.75 / $3.75 until 31 Dec then $1.50 / $7.50, 3.5 Flash-Lite $0.30 / $2.50. Any regional location costs 10% more, so we use `location=global`. The cost per build stays about $0.09 (about $0.17 with 2 custom parts).
- Vertex charges only for requests that return 200, so failed calls cost nothing.
- There is no free tier and no 20-a-day cap here; every call is billed to your balance. At about $0.10 a build, $30 is roughly 150 to 300 builds. The $3.50 spend cap (D-274) still protects friends' testing.
- I could not confirm the project's actual quotas from here. Day 1's first real call will show them.

**Actual cost:** unchanged. Vertex, like AI Studio, returns token counts and no dollar amount, so rows stay "exact tokens times official price" (`estimate`). The true charge is in Cloud Billing. Optional later (not planned): label each call with its run id so Cloud Billing can split cost per run.

**State of this PC (updated 2026-12-08):** ADC is set up and tested: a real call to Hydrogen, 3.8 Flash and 3.5 Flash-Lite on the `global` location all answered in 2 to 4 seconds. The quota project is `project-68ef90d3-5dcb-40da-b02` (not the `gen-lang-client` id still in `.env`, which must be replaced on Day 1). Please still confirm in Billing that this project holds the $30.

**Your steps (PowerShell):**
1. Install the CLI, then open a new terminal: `winget install Google.CloudSDK`
2. Log in so programs can use you (opens a browser; use the Google account that owns the billing): `gcloud auth application-default login`
3. Point at the project: `gcloud config set project project-68ef90d3-5dcb-40da-b02` and then `gcloud auth application-default set-quota-project project-68ef90d3-5dcb-40da-b02` (swap in another project id if billing is on a different one).
4. Turn Vertex on for it: `gcloud services enable aiplatform.googleapis.com`
5. In console.cloud.google.com, Billing, check that project shows your billing account and the $30 balance. The account you logged in with needs the "Vertex AI User" role (owners already have it).
6. Tell me. I'll run a test call and report.

**Code change after "Approve, start Day 1" (small):**
- `agents/gateway.py`: in `_google_client`, when `LLM_PROVIDER=vertex` and there is no `VERTEX_API_KEY`, build the client with `project` and `location` and no key, so the SDK uses ADC. About 6 lines. Keep the existing refusal if `GOOGLE_API_KEY` or `GEMINI_API_KEY` is set, because the SDK would use it instead of ADC; the `GEMINI_API_KEY` line in the main `.env` must be removed.
- `.env`: `LLM_PROVIDER=vertex`, `VERTEX_PROJECT`, `VERTEX_LOCATION=global`, same model lines.
- Tests: a client built without a key uses the project and location; the key-conflict refusal still works.
- Day 2: re-run the 9-brief evaluation, read tokens and cost from `llm_calls`, compare with Sonnet.
- No database migration.

The older sections below are kept for reference; where they mention the AI Studio key and free tier they are superseded by this revision.


**Day 2 finding (2026-12-06): the free tier allows only 20 requests per day per model on this key** (Google's 429 says `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, limit 20). The 1,500 per day in the screenshot was wrong. A build needs about 10 to 15 calls, so free tier cannot run real builds or evaluations. Paid tier (Tier 1, $5 prepay) is needed from here on.

Status: PLAN ONLY. Nothing has been changed in the code. Waiting for "Approve, start Day 1".
Branch to create on approval: `gemini-provider` (from `main`, not from `clarification-requests-fixes`).

## 1. What I found (checked today, 2026-12-06)

**Gemini is already a provider in FORGE.** `agents/gateway.py` already supports `LLM_PROVIDER=studio` (Google AI Studio API) and `vertex`. Each task already has its own model setting (`CLARIFICATION_MODEL`, `PLANNING_MODEL`, `PLANNING_FIX_MODEL`, `FRONTEND_MODEL`, `FRONTEND_FIX_MODEL`, `FRONTEND_VARIANT_MODEL`). So "adding Gemini" is mostly settings plus fixing the price table, not new code.

Two small gaps:
- The new key sits in `.env` as `GEMINI_API_KEY`, but the gateway reads `STUDIO_API_KEY` for AI Studio (on purpose, see D-184). Fix: rename the line in `.env`. No code.
- `LLM_PROVIDER` is still `openrouter`, so nothing uses Gemini yet.

**The key works.** I listed models with it. It is an AI Studio key (the `AQ.` prefix is Google's new key format). It is on the **free tier**: a test call to `gemini-4-carbon` was refused with "free_tier_input_token_count" quota exceeded; `gemini-3.8-flash` answered fine.

**Real model names.** The screenshot was mostly right, with one wrong name. I read Google's official model list (using the key) and the official pricing page (ai.google.dev/gemini-api/docs/pricing):

| Model id | Price per 1M tokens (input / output) | Free tier? |
|---|---|---|
| `gemini-3.1-flash-lite` | $0.25 / $1.50 | yes |
| `gemini-3.5-flash-lite` | $0.30 / $2.50 | yes |
| `gemini-3.8-flash` | $0.75 / $3.75 until 31 Dec 2026, then **$1.50 / $7.50** from 1 Jan 2027 | yes |
| `gemini-4-hydrogen` | $1.50 / $7.50 | yes |
| `gemini-4-neon` | $3 / $15 | **paid only** |
| `gemini-4-carbon` | $4 / $20 | **paid only** |
| `gemini-3.1-pro-preview` | $2 / $12 | paid only |

"Gemini 1.5 Pro" from the screenshot does not exist any more (not in the model list). Output price includes thinking tokens.

**Our price table is out of date.** `PRICES` in the gateway has `gemini-3.1-flash-lite` at $0.75 / $3.75 ("not listed"), but it is listed at $0.25 / $1.50. The other new models are missing, and a missing model is priced like the dearest one.

## 2. Free tier, the $300 credit, and rate limits

- **The $300 Google Cloud credit does not pay for Gemini API.** Google's billing page says Gemini API costs are excluded from the $300 free trial since March 2026. So the credit is no use here.
- **Free tier means $0, but two catches.** (1) Google may use free-tier content to improve its products, so friends' site details would go to Google. (2) Free-tier limits are low and not printed in the docs; they are shown only in your AI Studio rate-limit page (aistudio.google.com/rate-limit). I could not read your exact numbers. A build makes about 10 to 15 calls in 1 to 2 minutes with roughly 35,000 input tokens, so a single build is probably fine on free; several friends building at once will hit 429 errors. The gateway already retries a 429 and then tries the fallback model, but it will not fix a daily quota.
- **Paid tier is cheap to start.** Link a billing account in AI Studio and add a minimum of $5 prepaid credit (Tier 1). Tier 1 allows $10 spend per 10 minutes and a $250 cap, far above what FORGE needs. The Gemini 4 Neon and Carbon models only work on paid.
- **My advice:** build and test everything on free now. Switch to paid ($5 prepay) before friends test, for the higher limits and so their data is not used by Google.

## 3. Cost tracking: "actual cost" for Gemini

I checked a real Gemini reply. It contains only token counts (input, thinking, total) and no dollar amount. So Google does not report the cost per call, unlike OpenRouter. The real charge is only visible in Google's billing page (AI Studio, Billing).

What we can do, and it is the exact thing Google bills on: **exact token counts from the reply, times the official price for that model.** The existing `llm_calls` table already keeps tokens, cached tokens, thinking tokens, and the price used per row, so it needs no new columns. Rows from Gemini stay labelled `estimate`; rows from OpenRouter stay `provider` (real charge). I will not pretend the Gemini number is a charge reported by Google.

Fixes to make the number accurate (all small, in `agents/gateway.py`):
1. Correct and complete the price table: the models above, with a note on the 1 Jan 2027 price change of 3.8 Flash.
2. Charge cached input tokens at the cache price (Gemini cache price is 10% of input). Today they are charged full price, so the number is a little high.
3. Reply thinking tokens: I checked that Gemini's `output_tokens` already includes thinking, so the output side is right.
4. A free-tier call really costs $0. We keep recording the list price (what it would cost on paid), because that is the number you need to plan a budget. I will say this in the docs. The $3.50 spend cap would then count list price, which is the safe side.
5. A small script `scripts/gemini_prices.py` (like the OpenRouter one) that lists model ids from the API so a changed price or retired model is noticed. I will keep it short.

**Database:** no migration needed. (`cost_source` only allows `provider` or `estimate`, and Gemini fits `estimate`. If you would rather see a third label such as `computed`, that is a one-line migration and I will ask before touching it.)

## 4. Which model for which agent

Numbers come from your real runs in `llm_calls` (56 calls so far on Sonnet 5.5 and Luna through OpenRouter): a typical build is about 35,000 input and 8,000 output tokens, plus about 3,000 input and 5,000 output per model-written custom part. Gemini may think more or less than Sonnet, so treat the cost as an estimate until Day 2 measures it.

| Task | Recommended | Why |
|---|---|---|
| clarification | `gemini-3.5-flash-lite` (fallback `gemini-3.8-flash`) | Short extraction, small and cheap; your earlier test (D-218) found Flash-level Gemini matched Luna here |
| planning (site design) | `gemini-4-hydrogen` (your decision) | Stronger than Flash. Costs about $0.05 more per build today, and the same as 3.8 Flash from 1 Jan 2027. Works on free tier |
| planning_fix | `gemini-4-hydrogen` (fallback `gemini-3.8-flash`) | Same model as planning; fix rounds are short, so the cost is small |
| frontend_custom, frontend_variant, frontend_fix (the only model-written code) | `gemini-4-hydrogen` | Code is where quality matters and it is only about 2 calls per site. Hydrogen works on free tier. `gemini-4-neon` (paid only) is the upgrade if Hydrogen's code fails the build gate too often |

**Expected cost per build** (standard, not batch):

| Setup | Build without custom parts | Build with 2 custom parts |
|---|---|---|
| Recommended mix above (planning on Hydrogen) | about $0.09 | about $0.17 |
| Same, code on `gemini-4-neon` | about $0.09 | about $0.26 |
| Everything on `gemini-3.8-flash` | about $0.05 | about $0.10 |
| Everything on `gemini-4-hydrogen` | about $0.11 | about $0.19 |
| Today (Sonnet and Luna via OpenRouter) | about $0.10 | about $0.16 (measured, up to about $0.30) |

On the free tier all of these really cost $0. The $3.50 spend cap would last roughly 20 to 40 builds on the recommended mix.

## 5. Days of work (after your approval)

**Day 1: switch on, no behaviour change.** Create `gemini-provider`. Rename the key line in `.env` to `STUDIO_API_KEY` and set `LLM_PROVIDER=studio` plus the model lines (I will never print the key). Fix and complete `PRICES` and the cache price. Add tests in `tests/test_gateway.py` for the price of each model and the cache discount. Run the existing tests.

**Day 2: prove it with real calls.** Run the clarification and planning evaluation set on the recommended mix and read the cost back from `llm_calls`. Compare tokens and cost per task with the Sonnet numbers above, and check how many calls end `invalid_output` (Sonnet had 12 of 27 planning calls marked bad). Adjust the model per task from that. Add the small price-check script.

**Day 3: friends mode.** Decide free or paid with you, update the spend-cap note and `docs/friends-note.md`, write the decision log entry and progress rows.

Not in this plan, on purpose: batch mode (50% cheaper but slow), context caching setup, Google Search grounding, Vertex. They are not needed at this size.

## 6. Risks and open questions
- The 3.8 Flash price doubles on 1 Jan 2027. Planned for above.
- Free-tier limits are unknown until you read your AI Studio rate-limit page. Please check it once and tell me the requests-per-minute and per-day numbers for `gemini-3.8-flash` and `gemini-4-hydrogen`.
- Gemini thinking tokens can make output longer than Sonnet. Day 2 measures it.
- The pricing and model list are Google's today; they can change, which is why the price-check script is in Day 2.
