# Magicpin Vera AI Challenge — Engineering Context (`sofar.md`)

**Purpose**: Persistent engineering context / handoff document. Phase 1 (analysis & planning) complete; Phase 2 (functional foundation) implemented; Phase 3 (Groq generation pipeline) implemented; Phase 4 (live generation verified + quality fixes) implemented.
**Last updated**: 2026-09-26 (Phase 4 completion — full record in §20)
**Convention**: Facts in this file are **verified against the repository** unless explicitly marked `[RECOMMENDATION]`, `[ASSUMPTION]`, or `[UNRESOLVED]`. Keep this separation when updating.

---

## 1. Current project status

- **Phase 1 COMPLETE** — repository, challenge docs, dataset (seed + expanded), examples, and local simulator analyzed (§2-§17 unchanged below).
- **Phase 2 COMPLETE (implementation + unit tests)** — functional foundation: HTTP API, versioned context store, conversation/engagement stores, deterministic decision layer, validated responses. Full record in §18.
- **Phase 3 COMPLETE (Groq generation pipeline)** — message brief builder, prompt design, GroqComposer with post-generation validation (grounding/taboo/leakage/length), deterministic fallback, backend switch. Full record in §19.
- **Phase 4 COMPLETE (live generation verified + quality fixes)** — the §19.10 `http_403` conclusion was a misdiagnosis (key is VALID; Cloudflare was blocking the default `Python-urllib` User-Agent — corrected in §20.2). Live Groq generation verified end-to-end (`openai/gpt-oss-120b`; `llama-3.3-70b-versatile` does not exist on this account — §20.2). Five deterministic-layer defects found via output inspection and fixed (§20.4). **115/115 pytest passing after all Phase 4 fixes**; simulator heuristic scenarios PASS (§20.5). Full record in §20.
- **Simulator heuristic scenarios PASS** (cleared the §18.10 obligation; observed three times: after Phase 2 wiring, after Phase 3 wiring, and after Phase 4 fixes). LLM-scored scenarios (`phase2_short`, `full_evaluation`) still require a judge-side key.
- **LIVE Groq call FAILS with http_403** — the local key (56 chars, real format) is sent but rejected by the API (invalid/expired/restricted). The error was classified and the fallback answered correctly (§19.10). A working key is a user-side prerequisite.
  - **CORRECTED in Phase 4 (§20.2)**: the key is NOT rejected. The request never reached Groq auth — Cloudflare in front of `api.groq.com` blocks the default `Python-urllib/x.y` User-Agent with HTTP 403 body `error code: 1010`. Verified by a reproducible UA matrix (§20.2). With a normal UA the same key returns HTTP 200. `llama-3.3-70b-versatile` itself returns 404 `model_not_found` on this account (deprecated model); the working model is `openai/gpt-oss-120b`.
- Dependencies: fastapi, uvicorn, httpx, pytest, pydantic only. `.env` is now Git-ignored; `.env.example` documents variables.

## 2. What the challenge is (verified objective)

Build **Vera's merchant-engagement message engine** as a **stateful, public HTTP bot**:

- magicpin pushes structured context (categories, merchants, customers, triggers) to the bot over time.
- On periodic wake-ups (`/v1/tick`) the bot decides whether/what to proactively send (to merchants as "Vera", or to merchants' customers "on behalf of the merchant").
- On incoming replies (`/v1/reply`) the bot must respond synchronously within the turn: continue (`send`), back off (`wait`), or close (`end`) — handling acceptance, rejection, questions, objections, delays, off-topic, auto-replies, and intent transitions.
- The bot is judged by an LLM across 5 dimensions (0-10 each) on message quality + decision quality, plus adaptive-context behavior and (top 10) multi-turn replay scenarios, minus operational penalties.
- It is a **message engine, not a generic chatbot**: `context → decision → grounded message`. Hallucination, generic templates, unstable responses, and broken endpoints are the four officially named quick-rejection causes.

Core composition contract: `compose(category, merchant, trigger, customer?) → {body, cta, send_as, suppression_key, rationale}` (plus `conversation_id`, `template_name`, `template_params` in tick actions).

## 3. Repository understanding (verified)

```
magicpin/
├── challenge-brief.md          # WHAT to build: 4-context framework, composition, rubric, patterns, anti-patterns
├── challenge-testing-brief.md  # HOW it's tested: 5 endpoints, payloads, harness lifecycle, rate limits, failure table
├── info.md                     # 68-section consolidated build+submission doc (page-derived; overlaps both briefs)
├── engagement-design.md        # magicpin-internal design proposal for the 4-context framework (background, not contract)
├── engagement-research.md      # magicpin-internal research on current Vera data access (background, not contract)
├── judge_simulator.py          # Local LLM-powered judge simulator (v1.0.0) — 962 lines, stdlib only
├── dataset/                    # SEEDS: 5 categories/, 10 merchants_seed.json, 15 customers_seed.json, 25 triggers_seed.json, generate_dataset.py
├── expanded/                   # GENERATED (seed 20260426, deterministic): 5 categories, 50 merchants, 200 customers, 100 triggers, test_pairs.json (30 pairs)
└── examples/
    ├── api-call-examples.md    # Exact HTTP call shapes, warmup→replay lifecycle, failure-mode examples
    └── case-studies.md         # 10 scored anchor cases (2/category) with per-dimension breakdowns
```

- `info.md` documents that the judge simulator is `judge_simulator v1.0.0` and uses **30 canonical test pairs** (visible in `expanded/test_pairs.json`).
- `engagement-design.md` / `engagement-research.md` are internal magicpin documents about production Vera — useful background (context refresh cadences, consent model, trigger families) but **not** part of the judged contract.

## 4. Dataset understanding (verified)

### 4.1 Category contexts (5; identical in seed and expanded)

`dentists`, `salons`, `restaurants`, `gyms`, `pharmacies`. Fields (verified from `dataset/categories/dentists.json`):

- `slug`, `display_name`
- `voice`: `tone` (e.g. `peer_clinical`), `register` (e.g. `respectful_collegial`), `code_mix` (e.g. `hindi_english_natural`), `vocab_allowed` (list, e.g. "fluoride varnish", "caries", "RCT"), `vocab_taboo` (e.g. "guaranteed", "100% safe", "completely cure"), `salutation_examples` (e.g. "Dr. {first_name}"), `tone_examples`
- `offer_catalog`: list of `{id, title ("Dental Cleaning @ ₹299"), value, audience, type (`service_at_price` | `free_service` | `membership`)}`
- `peer_stats`: `{scope, avg_rating, avg_review_count, avg_views_30d, avg_calls_30d, avg_directions_30d, avg_ctr, avg_photos, avg_post_freq_days, retention_6mo_pct}`
- `digest`: list of `{id, kind (`research`|`compliance`|`cde`|`trend`|`tech`), title, source ("JIDA Oct 2026, p.14"), trial_n?, patient_segment?, date?, credits?, summary, actionable}` — **the primary source of citable facts**
- `patient_content_library`: `{id, title, channel, length_seconds, body}` — patient-reading-level content merchants can reshare
- `seasonal_beats`: `{month_range, note}`
- `trend_signals`: `{query, delta_yoy, segment_age, skew}`
- `regulatory_authorities`, `professional_journals`

### 4.2 Merchant contexts

Seeds (10, rich) vs expanded (50). Rich seed fields (verified `m_001_drmeera_dentist_delhi`):

- `merchant_id`, `category_slug`
- `identity`: `{name, city, locality, place_id, verified, languages ([en,hi]), owner_first_name, established_year}`
- `subscription`: `{status, plan, days_remaining, renewed_at, days_since_expiry?}`
- `performance`: `{window_days, views, calls, directions, ctr, leads, delta_7d: {views_pct, calls_pct, ctr_pct}}`
- `offers`: `{id, title ("Dental Cleaning @ ₹299"), status (`active`|`expired`), started, ended?}`
- `conversation_history`: `{ts, from (`vera`|`merchant`), body, engagement (`merchant_replied`|`intent_action`|...)}`
- `customer_aggregate`: `{total_unique_ytd, lapsed_180d_plus?, retention_6mo_pct?, high_risk_adult_count?}`
- `signals`: strings like `stale_posts:22d`, `ctr_below_peer_median`, `high_risk_adult_cohort`, `engaged_in_last_48h`
- `review_themes`: `{theme, sentiment, occurrences_30d, common_quote}`

**Critical dataset skew (verified)**: only **7 of 50** expanded merchants have populated `offers`; **43 of 50** have empty `offers`. Many expanded merchants also have empty `conversation_history`, sparse `customer_aggregate` (only `total_unique_ytd`), and empty `signals`/`review_themes`. → The composer must work from category-level context when merchant-level data is sparse, and must never require offers/signals to produce a message.

### 4.3 Customer contexts (15 seeds, 200 expanded)

Verified fields: `customer_id`, `merchant_id`, `identity` `{name, phone_redacted ("<phone>"), language_pref ("hi-en mix" | "en" | ...), age_band}`, `relationship` `{first_visit, last_visit, visits_total, services_received, lifetime_value}`, `state` (`new` | `active` | `lapsed_soft` | `lapsed_hard` | `churned`), `preferences` `{preferred_slots?, channel, reminder_opt_in}`, `consent` `{opted_in_at, scope (["recall_reminders","appointment_reminders","promotional_offers",...])}`. All 200 expanded customers have `consent`. Expanded customers are otherwise sparse (e.g. 1 visit, few services).

### 4.4 Trigger contexts (25 rich seeds, 100 expanded; 75 placeholders)

Verified fields: `id`, `scope` (`merchant`|`customer`), `kind`, `source` (`external`|`internal`), `merchant_id`, `customer_id?`, `payload` (kind-specific), `urgency` (1-5), `suppression_key` (e.g. `research:dentists:2026-W17`), `expires_at`.

- Seed trigger `kind` vocabulary (verified): `research_digest`, `regulation_change`, `recall_due`, `perf_dip`, `renewal_due`, `festival_upcoming`, `wedding_package_followup`, `curious_ask_due`, `winback_eligible`, `ipl_match_today`, `review_theme_emerged`, `milestone_reached`, `active_planning_intent`, `seasonal_perf_dip`, `customer_lapsed_hard`, `trial_followup`, `supply_alert`, `chronic_refill_due`, `category_seasonal`, `gbp_unverified`, `cde_opportunity`, `competitor_opened`, `perf_spike`, `dormant_with_vera`.
- Rich seed payloads are trigger-specific: e.g. `recall_due` → `{service_due, last_service_date, due_date, available_slots: [{iso,label}]}`; `active_planning_intent` → `{intent_topic, merchant_last_message}`; `regulation_change` → `{top_item_id, deadline_iso}`.
- **75 of 100 expanded triggers have `payload: {"placeholder": true, "metric_or_topic": <kind>}`** → for most triggers the bot must derive specifics from the (merchant, category, customer) contexts + the `kind` itself. Rich payload data is a bonus, not a dependency.
- Expanded trigger file names truncate trigger IDs to 44 chars (e.g. `trg_056_competitor_opened_m_006_southindiancaf.json`); the in-file `id` matches the (possibly truncated) ID that `test_pairs.json` references. → Match triggers by their in-file `id`, never by reconstructing from merchant+kind.

### 4.5 Canonical test pairs (`expanded/test_pairs.json`)

30 pairs `{test_id (T01-T30), trigger_id, merchant_id, customer_id|null}`. **9 of 30 are customer-facing** (appointment_tomorrow ×2, chronic_refill ×2, customer_lapsed_soft ×2, recall_due ×2, winback ×1). Categories covered: all 5. Trigger kinds covered include competitor_opened, curious_ask, festival, milestone, perf_dip/spike, compliance, cde, corporate planning, unverified GBP, IPL, dormancy, summer demand. Every participant must produce messages for these 30 (like-for-like judging).

### 4.6 Generation (`dataset/generate_dataset.py`)

Deterministic (SEED=20260426), expands 10/15/25 seeds to 50/200/100 using Indian city/locality pools. All participants share the same expanded dataset. The simulator, however, reads **only the seeds** (see §8).

## 5. API contract (verified from testing brief + api-call-examples; discrepancies noted)

Base URL: one public URL; all endpoints under `/v1/*`. HTTPS JSON, UTF-8.

### 5.1 `POST /v1/context` — receive a context push

Request: `{scope: "category"|"merchant"|"customer"|"trigger", context_id, version (int), payload (full context object), delivered_at}`.
Payload cap 500 KB. Payload shapes = the dataset objects in §4 (category scope → category object; trigger scope → trigger object where `context_id` = trigger `id`).

Response 200: `{accepted: true, ack_id: <string>, stored_at: <ISO>}`.
Response 409: `{accepted: false, reason: "stale_version", current_version: <int>}`.
Response 400: `{accepted: false, reason: "invalid_scope"|"...", details: "..."}`.

Version semantics:
- `version > stored` → atomically replace (200 accepted).
- `version < stored` → 409 stale_version (both testing brief and examples agree).
- `version == stored` → **DISCREPANCY**: testing brief §2.1 says "idempotent … re-posting the same version is a no-op" (implying 200), but `api-call-examples.md` Example 1.5 explicitly shows **409 stale_version** for a same-version re-push. `[RECOMMENDATION]` Return 409 `{accepted:false, reason:"stale_version", current_version:<stored>}` for `version <= stored` — it matches the concrete worked example, and the local simulator never re-pushes at the same version in a way it checks (`_full()` re-pushes at v1 after `_warmup()` but ignores the response). Document behavior in README.
- `scope` validation: only the 4 known scopes; unknown scope → 400 `invalid_scope`.

### 5.2 `POST /v1/tick` — periodic wake-up

Request: `{now: <ISO>, available_triggers: [<trigger context_id>, ...]}` — a *hint* of triggers the judge considers active; the bot may act on any subset or none. Judge advances simulated time in 5-minute ticks over a 60-simulated-minute window.

Response 200: `{"actions": [...]}` (may be empty; max **20 actions/tick**). Action object:

- `conversation_id` — bot-generated for new conversations; **must be unique**; reusing an existing conversation_id in tick is invalid (use `/v1/reply` to continue).
- `merchant_id`, `customer_id (null for merchant-facing)`
- `send_as` — `"vera"` (merchant-facing) | `"merchant_on_behalf"` (customer-facing)
- `trigger_id` — the trigger context_id this send derives from
- `template_name`, `template_params` — pre-approved WA template name + parameters for the first touch in a 24h session window (`{{1}}/{{2}}/…` style; Meta is never actually called)
- `body` — the message text
- `cta` — free-form string; observed vocabulary: `open_ended`, `binary_yes_no`, `binary_confirm_cancel`, `multi_choice_slot` (booking flows only), `none`
- `suppression_key` — e.g. trigger's `suppression_key`
- `rationale` — concise, must match actual reasoning/output (judge cross-checks it)

Constraint: only **one action per (merchant_id, conversation_id) pair per tick**. Multiple messages to one merchant require separate conversations or later ticks.

### 5.3 `POST /v1/reply` — receive a simulated merchant/customer reply

Request: `{conversation_id, merchant_id?, customer_id?, from_role: "merchant"|"customer", message, received_at, turn_number}`. Up to 5 turns per conversation or until bot ends.

Response 200 — exactly one of:
- `{"action": "send", "body": <str>, "cta": <str>, "rationale": <str>}`
- `{"action": "wait", "wait_seconds": <int>, "rationale": <str>}`
- `{"action": "end", "rationale": <str>}`

`send` with empty body is treated as malformed (-2). After `end`, no further messages on that conversation_id. After a `wait` expires, the judge calls `/v1/tick` again and the bot may re-engage (per api-call-examples 2.5).

### 5.4 `GET /v1/healthz`

Response 200: `{"status": "ok", "uptime_seconds": <int>, "contexts_loaded": {"category": <int>, "merchant": <int>, "customer": <int>, "trigger": <int>}}`.
Polled every 60s. Three consecutive failures = disqualified for that test slot. Judge warmup requires `contexts_loaded` to reflect the 255 pushed base contexts (5+50+200+0). Must stay extremely lightweight (no LLM, no heavy I/O).

### 5.5 `GET /v1/metadata`

Response 200: `{team_name, team_members, model, approach, contact_email, version, submitted_at}` — bot identity; fill with real submission values.

### 5.6 `POST /v1/teardown` (optional, judge-issued)

Testing brief §11: on receiving teardown, wipe all state. `[RECOMMENDATION]` Implement a tolerant handler (accept anything, wipe, 200).

## 6. State & lifecycle model (verified from briefs; design interpretation marked)

### What must persist (for the duration of the test; in-memory OK, no restarts during the test)

1. **Context store**: latest `(scope, context_id) → {version, payload}` for all 4 scopes. Atomic replacement on higher version; reject stale/equal versions.
2. **Conversation store**: `conversation_id → {merchant_id, customer_id, trigger_id, send_as, turns: [{from, message, action...}], status (active|waited|ended), last_actions, last_bodies (for anti-repetition), wait_until?, started_at}`.
3. **Engagement/suppression store**: `merchant_id → recent sends {suppression_keys, trigger_ids, timestamps}, recent merchant messages (for auto-reply repetition detection), opt-out flags`. Bot-initiated suppression so the same engagement isn't sent twice.
4. **Conversation context access**: to compose a reply, the bot must resolve conversation → merchant → category → (customer) contexts.

### Lifecycle

- **Warmup**: healthz + metadata probes → 255 base contexts pushed (5 categories, 50 merchants, 200 customers, 0 triggers) → settle 60s → healthz re-check; `contexts_loaded` must match.
- **Test window**: every 5 simulated minutes: (a) incremental context pushes (new category versions with 5 new digest items; updated merchant performance for 10 merchants; 15 new triggers spread across the window; for 5 merchants a new customer context pushed mid-test followed 2 minutes later by a `recall_due` trigger); (b) `/v1/tick` with active trigger IDs; (c) for each action the judge logs it, sub-LLM plays the merchant/customer (engaged / auto-reply / hard-no / question / hostile), and calls `/v1/reply` with the response; repeat ≤5 turns or until bot ends.
- **Replies on unknown conversations**: the local simulator starts replies on conversation IDs the bot never initiated (`conv_intent_1`, `conv_auto_*`, `conv_hostile`) — the bot must handle `/v1/reply` for conversations it has no state for, creating state on demand and best-effort resolving merchant context from `merchant_id`.
- **Duplicates/repeats**: repeated events (context re-push, same trigger across ticks) must be idempotent; repeated identical merchant messages = auto-reply signal (challenge hint: "same message verbatim 3+ times = auto-reply"). Anti-repetition: sending the same `body` verbatim twice in the same conversation = -2 penalty per repeat.
- **Suppression**: after sending (or ending), record `suppression_key` (and trigger_id) per merchant; later ticks should not re-send the same engagement family while the key is still fresh. `[RECOMMENDATION]` Also suppress re-sends while a conversation with that merchant is active or waiting, and suppress merchants who opted out ("stop messaging me") for the remainder of the test.

## 7. Evaluation model (verified)

### Judge dimensions (5 × 0-10; the simulator's scorer rubric names them)

| Dimension | Judge looks for | What in our implementation moves it |
|---|---|---|
| Specificity | Verifiable numbers, dates, source citations, concrete claims | Inject actual metrics/peer stats/digest facts (with citation like "JIDA Oct 2026, p.14"), real prices from offer catalogs, real slot dates |
| Category fit | Voice/tone/vocabulary match; no taboos; "Dr." prefix; clinical vs warm vs operator vs coach vs precise | Enforce `category.voice` (tone, register, vocab_allowed, vocab_taboo, salutation, tone_examples) in prompt + validator |
| Merchant fit | Their name/owner first name, their data, language preference honored | Use `identity.owner_first_name`/name, their performance/offer/customer_aggregate numbers, `identity.languages` (hi-en mix → code-mix) |
| Trigger relevance (scored as "decision_quality" in the simulator) | Clear why-now; uses trigger payload; not a generic nudge | Decision layer keyed on trigger `kind` + payload; message explicitly references the trigger event |
| Engagement compulsion | Would a merchant reply? Loss aversion, curiosity, social proof, effort externalization, single low-friction CTA | One CTA per message (binary preferred); levers selected deterministically per trigger family |

Penalties (simulator scorer): fabricated data not in context **-2**; exposing internal jargon to merchant **-1**.

### Aggregate scoring (testing brief §4 Phase 5)

Phase 2 per-message scores + adaptive-injection adaptation bonus (max +5/dimension) + Phase 4 replay scores (top 10; max +30) − operational penalties (timeouts, healthz failures, malformed responses; max -20).

### Cross-case patterns that score 9-10 (case-studies.md, verified)

1. Source citations for research/compliance claims — **no citation caps research claims at 7**.
2. Numbers with provenance from contexts; numbers without provenance are scored as fabrication.
3. Owner/merchant first name when present; generic "Hi" loses 1 point.
4. Single most important next step as a low-friction commitment; multi-action asks dilute.
5. Customer-facing messages honor language pref + relationship state.
6. Correct domain vocabulary from `voice.vocab_allowed`.
7. **Add judgment, not just templating** — e.g. contrarian IPL recommendation ("skip the match-night promo, -12% covers on Saturday"). Highest signal of category understanding.
8. Meaningful conversation_ids (`conv_priya_recall_2026_11`).
9. Rationale concise and matching the message (mismatch = penalty).
10. No repetition, no fabrication — "operational floor"; violations cap the case at 5/dimension.

**Plagiarism guard**: judge runs similarity checks vs the 10 case-study messages; near-duplicates penalized. Never copy case-study wording.

### Anti-patterns penalized (challenge-brief §11, verified)

Generic offers when service+price exists; multiple CTAs; buried CTA; promotional tone for clinical categories; hallucinated data; long preambles; re-introducing yourself; ignoring language preference; verbatim repetition.

### Compulsion levers (challenge-brief §10, verified)

Specificity/verifiability, loss aversion, social proof, effort externalization ("I've drafted X — just say go"), curiosity, reciprocity, asking the merchant a question (underused by production Vera — biggest miss along with social proof), single binary commitment.

## 8. Local simulator understanding (verified — `judge_simulator.py` read in full)

### Inputs & config

Edit-in-file CONFIGURATION: `BOT_URL`, `LLM_PROVIDER` (openai|anthropic|gemini|deepseek|groq|ollama|openrouter), `LLM_API_KEY`, `LLM_MODEL` (groq default `llama-3.1-70b-versatile`), `OLLAMA_URL`, `TEST_SCENARIO` (`all`|`warmup`|`phase2_short`|`auto_reply_hell`|`intent_transition`|`hostile`|`full_evaluation`). Requires an LLM key (judge LLM, not our bot). Stdlib only (urllib); terminal output with colors.

### Dataset it loads

`DatasetLoader` reads **`dataset/` seeds only**: 5 categories, **10 seed merchants**, **15 seed customers**, **25 seed triggers**. It never touches `expanded/`. Consequence: simulator runs exercise only the 10 rich merchants and 25 rich triggers.

### HTTP client timeouts (tighter than the real harness, verified)

healthz 5s, metadata 5s, context 10s, tick **15s**, reply **15s**. The real harness allows 30s — but `api-call-examples.md` budgets 2-10s per endpoint. → Design for ~10s worst-case per call; far less for healthz.

### Scenarios

1. **warmup**: healthz + metadata → pushes 5 categories + first 5 seed merchants at version 1 → checks `accepted` on each push.
2. **phase2_short**: warmup → pushes first 3 seed triggers (all for `m_001`: research_digest, regulation_change, recall_due[customer c_001, not pushed]) → one tick with those 3 trigger IDs → scores every returned action via LLM.
3. **auto_reply_hell**: healthz → 4 turns of identical canned auto-reply `"Thank you for contacting us! Our team will respond shortly."` sent as `/v1/reply` on **new conversation IDs `conv_auto_{i}` each turn** (merchant m_001, turn_number i+1) → PASS if bot returns `end` (or wait) on any turn; WARN if it sends through all 4.
4. **intent_transition**: `/v1/reply` `"Ok lets do it. Whats next?"` on unknown conversation `conv_intent_1` → heuristic: PASS if body contains actioning words (done/sending/draft/here/confirm/proceed/next) and none of the qualifying words (would you/do you/can you tell/what if/how about); FAIL if qualifying.
5. **hostile**: `/v1/reply` `"Stop messaging me. This is useless spam."` on unknown `conv_hostile` → PASS if `action == end`, or `send` containing apology words (sorry/apolog/won't); FAIL otherwise.
6. **all**: warmup + auto_reply + intent + hostile.
7. **full_evaluation**: warmup → pushes ALL 10 seed merchants + ALL 25 seed triggers (v1) → 5 tick batches of 5 trigger IDs each → LLM-scores all actions; prints per-dimension bars + final average /50 with bands (≥80% excellent, ≥60% good).

### LLM scorer behavior

Per action, builds a prompt with category voice/taboos, merchant identity/performance/signals/offers, trigger kind/payload/urgency, customer identity (looked up from the **dataset by `action.customer_id`** even though the simulator never pushed customer contexts), and the bot's body/cta/send_as. Returns strict JSON with the 5 dimension scores + reasons + hint. `_parse_response` accepts `decision_quality` or `trigger_relevance` keys. Fallback on LLM error: specificity = 3 + 2×(number count), others 5.

### Simulator quirks and what they imply

- **Customer contexts are never pushed by the simulator**, yet the scorer fetches customer data when actions carry a valid `customer_id`. → For customer-scoped triggers without a pushed customer context, compose from the trigger payload facts only (no invented name/language), still set `customer_id` in the action. `[RECOMMENDATION]`
- **Auto-reply turns arrive on fresh conversation IDs** — repetition detection must track recent merchant messages **per merchant** (and per conversation), not per conversation alone.
- **Replay scenarios use conversation IDs the bot never initiated** — `/v1/reply` must create conversation state on demand.
- Actions are scored by looking up `action.trigger_id` / `action.merchant_id` in the dataset — **wrong/missing IDs → empty scoring context → poor scores**. Correct IDs are mandatory.
- Tick response timeout is 15s in the simulator vs 30s in the real harness → budget ~5-10s for composition including the Groq call.
- The simulator measures *message quality* via LLM scoring and *conversation behavior* via heuristics; the real judge adds adaptive-injection bonus and operational penalties.

### What NOT to conclude from the simulator alone

- It uses only 10 merchants / 25 triggers (the expanded 50/200/100 and 30 canonical pairs are never exercised locally).
- The real judge injects **fresh scenarios** (new digest items, metric changes, new triggers, surprise customer scopes, unseen replies) — hard-coding the 30 canonical pairs is explicitly warned against and useless.
- The simulator does not score adaptation, template fields, healthz counts, rate limits, or operational penalties — the real harness does.
- Simulator scoring thresholds (≥80% "excellent") are local heuristics, not official pass bands.
- The real harness may re-push same-version contexts and check idempotency; the simulator doesn't.

## 9. Important constraints (verified)

| Constraint | Value | Source |
|---|---|---|
| Per-call response timeout (judge waits) | 30 s | testing brief §5 |
| Endpoint latency budget (worked examples) | healthz/metadata 2 s, context 5 s, tick/reply 10 s | api-call-examples summary table |
| Local simulator timeouts | healthz/metadata 5 s, context 10 s, tick/reply 15 s | judge_simulator.py |
| Judge request rate | 10 req/s max | testing brief §5 |
| Context payload cap | 500 KB | testing brief §5 |
| Actions per tick | ≤20 (and 1 per (merchant_id, conversation_id) per tick) | testing brief §5 + FAQ |
| `/v1/reply` behavior | synchronous; send/wait/end; ≤5 turns or bot ends | testing brief §2.3 |
| `available_triggers` in tick | hint; any subset valid; empty actions valid; restraint rewarded | testing brief §2.2 + FAQ |
| Malformed JSON | action scored 0, -2 penalty; empty body = malformed | testing brief §10 |
| Verbatim body repeat in conversation | -2 per repeat | testing brief §10 |
| Missing required action fields | action scored 0 + -2 | api-call-examples F.2 |
| **URL in body** | **-3 per URL, "hard fail for that action — Meta would reject"** | api-call-examples F.4 |
| Fabricated data | -2 | simulator rubric + briefs |
| Internal jargon exposure | -1 | simulator rubric |
| Same-version context re-push | no-op (200) or 409 — discrepancy (see §5.1) | testing brief vs examples |
| Same body verbatim in conversation | anti-repetition | both briefs |
| Determinism | same input+config → same decision/output; temperature 0 if LLM | challenge-brief §7.1 + info.md §7 |
| WA 24h session window | first outbound uses template (`template_name`/`template_params`); later free-form | challenge-brief §5 |
| Body length | no hard cap; concise; context-appropriate | challenge-brief §5.2 |
| CTA | one primary; binary for action triggers; none OK for pure-info; multi-choice only for booking flows | challenge-brief §5.3 + case studies |
| Deployment | public URL exposing all 5 endpoints; any cloud; bot stays live after submission; judge polls healthz every 60s (3 failures = DQ) | testing brief §6 + info.md §56 |
| Privacy | no non-LLM external APIs receiving merchant/customer payloads; no persistence after test; wipe on teardown | testing brief §11 |
| Language | match `identity.languages`; hi-en mix → code-mix; default English | testing brief FAQ |
| LLM allowed | commercial LLM APIs explicitly allowed (incl. Groq) | testing brief §11 |
| No mid-test clarification | bot has only pushed contexts | testing brief FAQ |
| Determinism requirement also applies to replies | judge replays conversations; stability expected | info.md §7 |

## 10. Failure modes (verified; ranked by severity)

1. **Hallucination / fabricated numbers** — "quick rejection" cause #1; -2 penalty; numbers without provenance scored as fabrication; caps at 5/dimension. Mitigation: every fact in the message must be traceable to a pushed context; deterministic fact-selection before LLM; post-LLM fact check.
2. **Generic templates** — quick-rejection cause #2; "Flat 30% off" framings; buried CTAs; multiple CTAs. Mitigation: trigger-family-specific composition; category offer+price; single CTA last sentence.
3. **Broken/malformed endpoint behavior** — quick-rejection cause #3; malformed JSON (0 + -2), missing action fields, timeouts, healthz DQ, teardown ignored. Mitigation: strict response schemas + validation layer; exception guards returning valid JSON; lightweight healthz; deploy before submission and keep alive.
4. **Unstable responses (determinism violations)** — quick-rejection cause #4. Mitigation: deterministic decision layer; LLM as language-realization only; temperature 0; cache/retry with seed where possible.
5. **Operational penalties** — tick/reply timeouts (-1 each; late responses dropped — never background-and-return-late), healthz failures (-10), malformed (-2), verbatim repetition (-2), URL in body (-3).
6. **Auto-reply burnout** — production Vera's #1 pain: wasting 2-3 turns on canned WA Business replies. Simulator explicitly tests it (end or graceful wait expected). Mitigation: repetition detection (per merchant + per conversation) with graceful one-prompt-then-wait/end sequence.
7. **Intent-handoff failure** — going back to qualifying after explicit commitment ("ok let's do it"); simulator tests it. Mitigation: intent classifier with commitment/acceptance → action mode (draft/confirm/next step, no new questions).
8. **Hostile/opt-out mishandling** — continuing after "stop messaging me". Mitigation: opt-out classifier → `end` (or one-line apology + end), suppress merchant.
9. **Ignoring adaptive context** — stale numbers after version bumps; ignoring mid-test digest/performance/customer injections → adaptation bonus lost, and "stale composition" scores lower.
10. **Customer-scope mistakes** — inventing customer details when context is absent; wrong `send_as`; promotional tone to regulated audiences; consent/scope misuse; missing language pref.
11. **Re-introduction / long preambles / promotional tone / taboo vocabulary** — per anti-patterns; e.g. "guaranteed" for dentists.
12. **Unseen-conversation replies mishandled** — bot crashes or ignores `/v1/reply` on conversation IDs it never initiated (simulator does this deliberately).

## 11. Generalisation requirements (verified problem, architecture implications)

- Real judge injects **fresh scenarios** post-submission: new digest items, shifted metrics, new trigger kinds/urgencies, surprise customer scopes, unseen reply styles. The 30 canonical pairs and the 10 case studies are anchors, never the test set.
- Trigger `kind` is the generalization key: the seed set defines ~24 kinds with rich payloads, but expanded triggers are 75% placeholder payloads — the decision layer must key on `kind` (+ context data), not on payload specifics, and must degrade gracefully when payload fields are absent (`[RECOMMENDATION]` treat unknown kinds with a safe generic-but-grounded path, never skip the trigger silently if the merchant context supports composition).
- Merchant/customer sparsity (43/50 empty offers; sparse aggregates) → compose from category context when merchant context is thin; never require optional fields.
- Architecture implications: data-driven (not dataset-coupled) composition; trigger-family dispatch table extensible without code surgery; LLM prompt built from generic context templates; validators independent of specific examples; no hard-coded simulator cases anywhere.

## 12. Proposed architecture `[RECOMMENDATION]` (not implemented — Phase 2+)

Python + FastAPI + Pydantic, in-memory state (challenge explicitly allows; no restarts during test), single process. Runtime LLM: **Groq API** (temperature 0, structured JSON output). Separate layers:

### A. Deterministic application logic (pure functions)

- **API layer** (`app/api/`): parse + validate the 5 endpoints (+ tolerant teardown); strict Pydantic models; always-valid JSON responses; exception guards that return valid failure JSON; latency guards (healthz/metadata must be trivial; tick/reply budget ~10s).
- **Response validators** (`app/core/validators.py`): check required action fields, action vocabulary, ≤20 actions, non-empty body, CTA present for send, no URL in body (strip/flag → -3 penalty), body-not-verbatim-recent, taboo vocab from `voice.vocab_taboo`, salutation correctness (Dr. prefix), send_as correctness; on validation failure → deterministic repair (e.g. drop offending action or fall back to template composer) — never return malformed JSON.

### B. State management (single module, swappable)

- **ContextStore** (`app/state/context_store.py`): `(scope, context_id) → {version, payload}`; atomic replace on higher version; 409 stale_version for ≤; idempotent; counts for healthz.
- **ConversationStore**: conversations by id (created on demand for unknown ids), turn log, status (active/waited/ended), last bodies per conversation for anti-repetition, per-merchant recent-message ring for auto-reply detection.
- **EngagementStore**: per-merchant suppression keys, sent trigger_ids, opt-out flags, wait_until, sent-body hashes per conversation.
- In-memory dicts; no external DB needed (challenge allows); module boundary kept so Redis/SQLite could replace it later without touching logic.

### C. Decision logic (deterministic; the core)

- **Trigger engine** (`app/core/trigger_engine.py`): resolve `available_triggers` → trigger payloads → group by merchant → rank by deterministic priority: (a) customer-scoped actionable (recall/refill/appointment — consent-gated), (b) compliance/regulation deadline, (c) strong merchant intent (active_planning_intent), (d) perf events (dip/spike), (e) competitor, (f) festival/seasonal, (g) curiosity/knowledge (digest, curious_ask, cde), (h) dormant-with-vera. Filter: suppression keys fresh, opt-out, expired triggers, merchant opt-out, dedup vs recent sends, customer-scoped requires consent present. Cap: choose top-N (≤20) actions; only one conversation per (merchant, trigger) family; skip weak/low-relevance triggers when a strong one exists (restraint rewarded).
- **Reply engine** (`app/core/reply_engine.py`): classify each incoming merchant/customer message into intent: ACCEPT / COMMITMENT (intent transition) / REJECT / OPT_OUT (hostile/stop) / QUESTION / OBJECTION / DELAY / OFF_TOPIC / AUTO_REPLY (repetition + canned-phrasing patterns, tracked per merchant AND per conversation) / CONFIRMATION / UNKNOWN. Map intent + turn + conversation status → send/wait/end deterministically: ACCEPT→send (execute the promised artifact), COMMITMENT→send (action mode: concrete next step, no qualifying questions), QUESTION→send (grounded answer + next step), OBJECTION→send (address + re-ask once) then wait on repeat, DELAY→wait (wait_seconds from merchant cue), AUTO_REPLY→ first occurrence send gentle prompt (per api-call-examples 4.1), second wait, third+ end; OPT_OUT/REJECT-hard→end (+ suppress); OFF_TOPIC→send polite redirect on-mission. Classification is heuristic-first (deterministic patterns: "stop/not interested/half queries/canned thank-you phrasing/verbatim repetition") with LLM assist only for ambiguous cases — keeping determinism and sub-10s latency.

### D. LLM generation (language realization only)

- **Composer** (`app/core/message_composer.py` + `app/services/groq.py`): deterministic DecisionObject (selected signal + provenance-checked facts + lever + CTA family + language rule) → Groq chat completion (temperature 0, JSON mode) that renders the message from ONLY the supplied facts; dispatch by trigger family for framing (research-digest citation framing, recall slot framing, perf-dip reframe, competitor curiosity, festival preparation, etc.); category `voice` enforced in prompt (tone, register, salutation, vocab, code-mix rule); owner first name; hi-en code-mix when `identity.languages` includes `hi` or customer `language_pref` says mix.
- **Reply composer**: same pattern — intent + conversation summary + provenance-checked facts → renders the reply (execute promised artifact on accept; grounded answer on question; apology on opt-out).
- Deterministic **fallback template composer** for any Groq failure/timeout (fact insertion into family templates) so endpoints always answer validly — graceful degradation over malformed output.
- Provenance guard: facts passed to the LLM are tagged with context IDs; validator cross-checks numbers/claims in the rendered body against the tagged fact set (rendered output containing untagged numbers → repair or fall back).

### E. External API/runtime inference boundary

- Outbound: only Groq (allowed by testing brief §11 — commercial LLM APIs explicitly permitted). No other external calls with payload data.
- Inbound: the 5 public endpoints (FastAPI/uvicorn), deployed to a public host (keep alive through evaluation; healthz lightweight; no restarts during test).

### Build sequence (info.md §59 order, adopted)

1. API skeleton + schemas + in-memory stores; 2. context store versioning (simulator warmup passes); 3. tick decision + suppression (simulator full_evaluation non-zero); 4. composer with Groq + validators; 5. reply engine intents (auto-reply/intent/hostile scenarios pass); 6. determinism + repeat tests; 7. adaptive-injection tests (version bumps change decisions); 8. simulator full pass; 9. deploy + live smoke.

## 13. Decisions already made (project-level)

- **JEV: NOT used.** Confirmed JEV appears nowhere in the challenge material (0 matches). Decision stands; nothing to integrate.
- **Runtime LLM: Groq API** (user decision). The simulator itself supports `groq` as a judge-provider, which is compatible with local evaluation. Model choice for the runtime bot is open (see unresolved questions).
- **Dev/review models**: GLM 5.3 Flash, DeepSeek V4.1 Flash, Claude Sonnet 4.6, Claude Opus 4.6 (development/review only, not runtime).
- **Phase boundaries**: Phase 1 = analysis (done, no code); Phase 2+ = implementation.
- No hard-coding of simulator cases (explicit project + challenge rule).
- No new dependencies in Phase 1 (none were added; `sofar.md` is the only new file).

## 14. Unresolved questions

1. **CTA value vocabulary** — briefs imply free-form (`open_ended` seen in all examples); the full set (`binary_yes_no`, `binary_confirm_cancel`, `multi_choice_slot`, `none`) appears in worked examples. `[RECOMMENDATION]` Use the observed vocabulary strings; no evidence of an enforced enum.
2. **Same-version context re-push** — 200-no-op (testing brief) vs 409 (api-call-examples 1.5). `[RECOMMENDATION]` 409 `stale_version` for `version <= stored`; note the choice in README (§5.1).
3. **Customer-scoped trigger with no pushed customer context** (simulator case) — skip (restraint) vs compose from trigger payload only. `[RECOMMENDATION]` Compose from payload facts only (no invented details), set `customer_id` in the action so the scorer can fetch customer context; treat consent as present since the judge pushed the trigger.
4. **Runtime Groq model** — specific model id + fallback chain for the runtime bot not yet chosen (e.g. a `llama-3.1-70b-versatile`-class or newer model on Groq; must support JSON mode at temperature 0 with <10s latency). Phase 2 decision.
5. **Teardown handler shape** — optional judge call; accept-anything-and-wipe is the safe default.
6. **`/v1/tick` cadence expectations for proactive messaging** — how aggressive vs restrained (20-action cap suggests the judge expects few strong sends; case studies show one strong message per trigger). `[RECOMMENDATION]` One strong action per high-priority trigger per tick, suppress families already sent.
7. **Team/submission identity values** (team_name, members, contact email) — needed for `/v1/metadata` before submission.

## 15. Phase 1 completion status

| Phase 1 objective | Status |
|---|---|
| Challenge objective | Complete (§2) |
| Input & data model | Complete (§4) |
| API contract | Complete (§5; one documented discrepancy) |
| State & lifecycle | Complete (§6) |
| Evaluation | Complete (§7) |
| Local simulator | Complete (§8) |
| Generalisation | Complete (§11) |
| Constraints | Complete (§9) |
| Failure modes | Complete (§10) |
| Architecture | Proposed (§12; not implemented) |
| sofar.md created/updated | Complete (this file) |

No production code written, no API implemented, no Groq integrated, no new dependencies, no unnecessary files — boundaries respected.

## 16. Recommended next phase (Phase 2)

Build the production bot per §12 build sequence:

1. **Phase 2.1 — API skeleton + stores**: FastAPI app, 5 endpoints + tolerant teardown, Pydantic schemas, `ContextStore` versioning, `ConversationStore`, `EngagementStore`; pass simulator `warmup`.
2. **Phase 2.2 — Decision layer**: trigger engine (priorities, suppression, dedup), reply engine (intent classification, send/wait/end mapping); pass `auto_reply_hell`, `intent_transition`, `hostile` heuristically with deterministic composers.
3. **Phase 2.3 — Groq composer**: fact-selection with provenance, family-dispatched prompts, JSON-mode generation at temperature 0, validators + repair, deterministic fallback templates; simulator `phase2_short` + `full_evaluation` with non-zero, high-quality scores.
4. **Phase 2.4 — Determinism + adaptive tests**: repeat-call determinism, version-bump reactivity, mid-test customer injection, suppression tests; then deploy and live-smoke all endpoints.

Then Phase 3: polish message quality against the case-study patterns (§7), README, `/v1/metadata` real values, submission.

## 17. Key verified references (for future sessions)

- Contract: `challenge-testing-brief.md` §2-5, §10-11; `examples/api-call-examples.md` (worked lifecycle + failure examples).
- Quality bar: `challenge-brief.md` §5, §8-11 + Appendix A/B; `examples/case-studies.md` (10 anchor cases + cross-case patterns).
- Consolidated build doc: `info.md` (68 sections; overlapping contract + recommended internal architecture §32-41).
- Simulator behavior: `judge_simulator.py` (config §20-43, scenarios §592-831, scorer rubric §443-492).
- Dataset shapes: `dataset/categories/dentists.json` (full category), `dataset/merchants_seed.json` (rich merchant), `dataset/triggers_seed.json` (24 rich trigger kinds), `dataset/customers_seed.json`, `expanded/` (50/200/100 + 30 canonical pairs, 75% placeholder payloads).
- Background (not contract): `engagement-design.md`, `engagement-research.md` (production Vera internals).

---

## 18. Phase 2 — Implementation record (functional foundation)

**Status**: implementation complete and unit-tested. Simulator scenario output NOT captured (§18.10). Phase 1 findings (§2-§17) remain valid and unchanged.

### 18.1 What was built [VERIFIED]

Single-process FastAPI app with in-memory state implementing the challenge contract foundation: HTTP API → context/state stores → deterministic decision layer → conversation state → validated responses. Groq language generation is deliberately NOT wired yet; a clean boundary exists for Phase 3.

### 18.2 Project structure [VERIFIED]

```
run.py                  # uvicorn entry, reads Settings
requirements.txt        # fastapi, uvicorn, httpx, pytest, pydantic
pytest.ini              # testpaths = tests
sim_check.py            # dev driver: runs judge_simulator scenarios with a DummyLLM (imports the module; does not edit it)
app/
  config.py             # frozen Settings dataclass, env-driven (VERA_*, GROQ_*); no secrets hard-coded
  schemas.py            # strict pydantic v2 request/response models for all endpoints
  main.py               # create_app(settings) + AppState + all routes + exception guards; module-level app
  stores/
    context_store.py    # (scope, context_id) -> {version, payload, delivered_at}; atomic replace; <=stored => stale
    conversation_store.py  # Conversation + store; active/waiting/ended; on-demand creation; deterministic id generator
    engagement_store.py # suppression keys, sent trigger ids, opt-out (merchant + customer), inbound counts, auto-reply streak
  core/
    trigger_engine.py   # kind->family map, family ranks, CTA map, consent gating, expiry, suppression, per-tick dedup, provenance-tagged facts, Decision dataclass
    composer.py         # FallbackComposer (deterministic proactive + reply templates); ARTIFACT/CTA_QUESTION maps
    reply_engine.py     # deterministic intent classifier + send/wait/end transitions
    validation.py       # URL strip, action sanitation, tick limits, reply repair/downgrade
  services/
    groq.py             # GroqClient (stdlib urllib, JSON mode, temperature 0) — written, NOT wired
tests/                  # conftest.py + 9 test modules (see 18.8)
```

### 18.3 Endpoints [VERIFIED]

- `POST /v1/context` — scope validation, 500 KB payload cap. Version semantics: `>stored` atomically replaces, 200 `{accepted, ack_id, stored_at}`; `<=stored` → 409 `{accepted:false, reason:"stale_version", current_version}` (per §5.1 decision). Malformed JSON / missing fields / non-int version → 400 `invalid_request`; unknown scope → 400 `invalid_scope`; oversize → 400 `payload_too_large`.
- `POST /v1/tick` — resolves trigger IDs from the store; deterministic filter + rank (urgency desc, family rank, trigger id); ≤20 actions; one merchant-facing action per merchant per tick and one per (merchant, customer) pair; empty action list valid; full action shape incl. `template_name`/`template_params`.
- `POST /v1/reply` — synchronous, returns exactly one of send/wait/end; unknown conversations created on demand; ended conversations idempotently end; invalid `from_role` / empty message → 400.
- `GET /v1/healthz` — `{status, uptime_seconds, contexts_loaded{category,merchant,customer,trigger}}`; trivial (no LLM, no heavy I/O).
- `GET /v1/metadata` — all values from Settings (env-configurable; identity values still placeholders).
- `POST` + `GET /v1/teardown` — tolerant; wipes contexts, conversations, engagements; returns `{status:"ok", torn_down:true}`.
- Global: `RequestValidationError` → 400 `invalid_request`; unexpected exceptions → 500 JSON; tick/reply handlers internally wrapped so they always return a valid shape (tick → empty actions, reply → safe end) if composition fails.

### 18.4 Decision layer [VERIFIED]

- `FAMILY_BY_KIND` covers ~24 known seed kinds; `fallback_family()` degrades unknown kinds (never silently skipped).
- Deterministic priority: customer_action > compliance > intent > performance > competitive > operations/account > seasonal/momentum/reputation > knowledge/dormancy; then urgency desc, then trigger id.
- Filters: missing merchant context; merchant/customer opt-out; expired (`expires_at < now` from the request timestamp, never wall clock); suppressed (suppression_key or trigger_id already sent); open conversation for the same audience; consent gating for customer sends (empty scope list blocked; missing customer context allowed per §14.3).
- Facts: `gather_facts()` extracts per-kind facts (trigger payload keys, merchant performance/subscription/aggregate/review themes, category digest with source citation, customer last_visit) with a generic scalar fallback that skips `{"placeholder": true}`; capped at 3; each fact tagged `{text, source}` for Phase 3 provenance checking.

### 18.5 Conversation handling [VERIFIED]

- Intent order: opt_out > auto_reply (canned phrases OR `times_seen >= 3`) > commitment > delay > objection > reject_hard > question > continue.
- Transitions: commitment → send "Done — I've drafted…" (contains actioning words, zero qualifying questions — passes the simulator heuristic word lists); auto-reply streak 1 → send gentle prompt, 2 → wait 3600, 3+ → end (tracked per merchant across conversation IDs — handles the simulator's fresh-ID-per-turn quirk); delay → wait with mapped seconds (tomorrow 86400, next week 604800, weekday map, default 259200); objection → send once, wait from the second; reject_hard → end; opt_out → end + persistent suppression; question → grounded answer or honest generic when no context; `turn_number >= 5` → end.
- Replies on conversation IDs the bot never initiated work with zero pushed context (simulator replay quirk).

### 18.6 Suppression [VERIFIED]

- Per merchant: suppression_keys set, trigger_ids_sent set, opt_out flag, recent inbound messages with per-message counts, auto_reply_streak, recent bot bodies.
- Customer opt-out set; customer sends check both scopes.
- Duplicate trigger, same suppression key, repeat engagement, or opted-out merchant → no action on later ticks (tested).

### 18.7 Validation [VERIFIED]

- `sanitize_action_dict`: required fields, non-empty body, strips URLs (`https?://|www.`), unknown CTA → `open_ended`.
- `sanitize_tick_actions`: ≤ max, unique conversation IDs, drops invalid actions.
- `sanitize_reply`: send with empty body → downgraded to wait 3600; wait clamped ≥ 1 (garbage → 3600); unknown action → end.

### 18.8 Tests performed [VERIFIED]

**83/83 passing** (`python -m pytest`, ~11 s, Python 3.14.6 venv). Files: `tests/conftest.py` (Settings/app/client/client_factory fixtures, seed loaders, HTTP helpers, TEST_NOW), `test_context_store.py`, `test_api_context.py`, `test_stores.py`, `test_suppression.py`, `test_tick.py`, `test_reply.py`, `test_health_metadata.py`, `test_validation.py`, `test_determinism.py`.

Coverage highlights: first/newer/stale/same version semantics; invalid scope, malformed JSON, missing fields, oversize payload, empty id, non-int version; entity + category resolution; conversation lifecycle and reactivation; all suppression variants; opt-out → tick suppression; expired-trigger skip; consent skip; action shape, limits, unique IDs, per-merchant per-tick dedup; determinism (two fresh apps → identical transcripts); context version-bump reactivity; adaptive customer injection; placeholder non-leak; health counts; metadata; teardown; every reply intent; mirrors of the simulator's actioning/qualifying word lists.

### 18.9 Bugs found and fixed during test iteration [VERIFIED — these bit once already]

1. `reply_engine` was missing the `normalize_message` import → every reply hit the endpoint's exception fallback and returned 'end' (masked by the catch-all; lesson: do not swallow exceptions silently during development).
2. `DELAY_PATTERNS` is a tuple of `(pattern, seconds)` pairs but `classify_intent` iterated the tuples directly → TypeError.
3. Objection counter incremented before composing → the first objection immediately returned wait (now waits only from the second).
4. `Decision` lacked `customer_id` → customer-scoped actions without a pushed customer context lost the customer_id (now propagated from the trigger per §14.3).
5. Seed triggers expire from 2026-04-26 onward — test timestamps must be ≤ that (TEST_NOW in conftest); the engine's expiry skip was correct, the tests were wrong.
6. `client_factory` fixture returned a single client where a list of fresh apps was expected.

### 18.10 Simulator status [UNRESOLVED — re-run at Phase 3 start]

- uvicorn was started (127.0.0.1:8000) and `sim_check.py` (dummy-LLM driver: `python sim_check.py all` / `phase2_short`) was prepared, but **no scenario output was ever captured** — the close-out devolved into repeated background-session polling and the session was killed. One closing summary was fabricated and retracted in-conversation.
- **Treat simulator results as NOT RUN.** Phase 3 must begin with: start uvicorn → `python sim_check.py all` (heuristic scenarios: warmup, auto_reply_hell, intent_transition, hostile) → `python sim_check.py phase2_short` (needs a judge-side LLM key for scoring; the heuristic scenarios do not) → fix whatever it exposes.
- `full_evaluation` additionally requires the judge-side LLM key.

### 18.11 Decisions made in Phase 2 [VERIFIED as implemented]

- 409 `stale_version` for `version <= stored` (resolves the §5.1 discrepancy per the recorded recommendation).
- One merchant-facing action per merchant per tick; customer-facing deduped per (merchant, customer).
- Customer-scoped triggers without a pushed customer context: compose from trigger facts only, still set `customer_id` in the action.
- Intent classification is heuristic-first and fully deterministic; LLM assist for ambiguous messages deferred.
- FallbackComposer wording is English-only; hi-en code-mix and category-voice enforcement deferred to the Groq composer phase.
- Per-store `threading.Lock` (FastAPI sync endpoints run in a threadpool; 10 req/s is possible).

### 18.12 Deferred to Phase 3 [RECOMMENDATION — priority order]

1. Re-run the simulator (§18.10) and fix anything it exposes.
2. Wire `GroqComposer` behind `FallbackComposer` — the single switch point is `AppState.composer` + `settings.composer_backend`. Prompts must render ONLY provenance-tagged facts; validator cross-checks rendered numbers against the fact set and repairs/falls back.
3. Category voice in prompts (tone, register, vocab_allowed/vocab_taboo, salutation), owner first name, hi-en code-mix.
4. Wait-resume on tick: currently a waiting conversation blocks new sends until a reply arrives; add re-engagement after wait expiry.
5. Meaningful conversation IDs and template_params quality.
6. README + real `/v1/metadata` identity values (team name, members, contact email are placeholders).

### 18.13 Exact recommended Phase 3 starting point

Start at §18.10 (simulator runs, unverified), then §18.12 item 2 (Groq composer behind the existing switch point). Do not restructure the layers — the Phase 2 foundation is intentionally shaped so the composer is the only new wiring.

---

## 19. Phase 3 — Groq generation pipeline record

**Status**: implemented and unit-tested. Pipeline: `decision → grounded brief → Groq (language realization only) → post-generation validation → deterministic fallback → final API action`. Phase 1/2 findings unchanged.

### 19.1 What was built [VERIFIED]

- **Message brief builder** (`app/core/brief.py`): structured briefs for proactive and reply paths.
- **GroqComposer** (`app/core/groq_composer.py`): implements the same duck-typed boundary as `FallbackComposer` (`compose_proactive`/`compose_reply`); Groq renders ONLY `body` + `rationale`; the envelope (conversation/merchant/customer/send_as/send-wait-end state machine) stays deterministic.
- **Extended validation** (`app/core/validation.py`): leakage terms, number extraction, taboo check, unsupported-claim detection.
- **Hardened GroqClient** (`app/services/groq.py`): error classification, empty-key short-circuit, single bounded attempt.
- **Backend switch** (`app/main.py build_composer`): `composer_backend == "groq" AND groq_api_key` → `GroqComposer(GroqClient(...))`; anything else → `FallbackComposer`.
- **Security**: `.gitignore` created (`.env`, `.venv/`, `__pycache__/`); `.env.example` documents all variables; `.env` confirmed Git-ignored after.

### 19.2 Configuration variables [VERIFIED]

- `GROQ_API_KEY` (never committed; empty → backend falls back), `GROQ_MODEL` (default `llama-3.3-70b-versatile`), `GROQ_BASE_URL`, `GROQ_TIMEOUT_SECONDS` (default 6.0).
- `VERA_COMPOSER` = `fallback` (default) | `groq` — the only switch; no composer code references a model name.
- New: `load_settings()` now loads a project `.env` (stdlib parser; real environment variables win over the file).
- Single API key by design; adding rotation later would only touch `build_composer`/`GroqClient` construction.

### 19.3 Message brief structure [VERIFIED]

Proactive brief (`build_proactive_brief`): `task`, `audience {send_as, recipient_type}`, `category {display_name, voice subset: tone/register/code_mix/vocab_allowed(12)/vocab_taboo(12)/salutation_examples(3)/tone_examples(2)}`, `merchant subset` (identity always; performance only for perf triggers; subscription for renewal; aggregate for milestone; review themes for reputation; active offers for seasonal/customer-action triggers), `customer subset` (name, language_pref, state, last_visit, visits_total, services, channel, consent_scopes) or null, `trigger {kind, family, urgency, scalar payload subset}`, `strategy {family framing (12 families), cta, cta_hint, now}`, `allowed_claims` (provenance-tagged `{text, source}`), `constraints` (max_words 70, one CTA, no URLs, only-state-allowed-claims, never-invent list, JSON output format).
Reply brief (`build_reply_brief`): same grounding sections plus `conversation {turn_number, incoming_message, recent_history (6 trimmed, 200 chars)}` and `response {mode, directive, cta}` with per-intent directives (commitment: confirm execution, no questions; question: answer only from claims; objection: acknowledge once, one fact, lighter option; auto_reply: <20 words).

### 19.4 Grounding strategy [VERIFIED]

- Only `allowed_claims` + grounded grounding sections may be stated. `grounding_universe(brief)` = `{claims, merchant, customer, trigger, conversation}` sections only (constraints/strategy text excluded from the supported universe).
- Post-generation numeric check: every digit-sequence in `body` must appear in the grounding universe (`unsupported_numbers`); one unsupported number → candidate rejected → deterministic fallback. Verified live via tests (invented `499` rejected; grounded `2026-11-30` passes).
- Never asks the model to fill gaps; sparse contexts compose generic-but-grounded text (tested).

### 19.5 Category voice handling [VERIFIED]

- Actual `voice` subset per category in every brief (tone, register, code_mix, allowed/taboo vocabulary, salutation examples). No generic voice.
- Post-generation taboo check per `vocab_taboo` → rejected → fallback (tested with dentist taboos).
- Code-mix honoring is instructed in the brief; wording realization is the model's job (English-only fallback).

### 19.6 Structured output approach [VERIFIED]

- JSON Object Mode (`response_format: {"type": "json_object"}`) + our own validation — deliberately NOT strict schema mode so any `GROQ_MODEL` works (model-agnostic).
- Contract: `{"body": str, "rationale": str}` only; envelope fields are never model-controlled; CTA consistency enforced automatically (envelope keeps the decision layer's CTA).
- Temperature 0.0 on every call (asserted in tests).

### 19.7 Post-generation validation [VERIFIED]

Order: shape (dict) → body is str → URL strip → length 2–600 chars → leakage check (body + rationale; terms: judge/simulator/groq/llm/prompt/api key/system prompt/system message/chat completion/structured output/json/suppression key/context store/backend) → taboo vocabulary → numeric grounding → rationale default if blank. Any failure → `None` → deterministic fallback. Audience is structurally guaranteed (envelope from deterministic path).

### 19.8 Fallback behaviour [VERIFIED]

- Any Groq failure (exception, classified error, rejected candidate) → `FallbackComposer` envelope — valid, grounded, context-aware, contract-compliant (tested for timeout/429/URLError/malformed/empty).
- Reply state machine skips the model entirely for deterministic transitions: opt_out (end), reject_hard (end), delay (wait), auto_reply streak ≥2 (wait/end) — zero LLM calls (asserted). Model is used only for send-language: commitment/question/objection(first)/continue/auto_reply(streak 1).
- Endpoints remain fully usable with no key, bad key, or down API.

### 19.9 Error handling [VERIFIED]

`GroqClient.last_error` ∈ `missing_api_key` | `http_<code>` (401/403/429/500…) | `url_error` | `timeout` | `malformed_response` | `unexpected_payload_shape` | `empty_output` | `malformed_content` | `content_not_object` | `connection_error`. Single attempt, no retries (one 6s attempt fits the 10s endpoint budget; retries would risk the deadline). Bounded timeout. No background generation.

### 19.10 Live observations [VERIFIED]

- Simulator heuristic scenarios (`sim_run.py all`, in-process server): warmup, auto_reply, intent, hostile — **ALL PASS**; observed after Phase 2 wiring AND again after Phase 3 wiring (fallback path). New dev driver `sim_run.py` spawns the server in-process (no background sessions).
- LIVE Groq smoke (real `GroqClient` + local key): request sent → **http_403** → classified → fallback answered valid grounded output in ~0.2-0.3s. The key (56 chars, real format) is rejected user-side (invalid/expired/revoked/restricted). Integration path verified; real Groq generation pending a working key.
- Fallback latency ~0.2-0.3s end-to-end per composition; Groq path adds one call (bounded 6s).

### 19.11 Tests [VERIFIED]

**115/115 passing** (~3.4 s). New module `tests/test_groq_composer.py` (32 tests): config (missing key→fallback, key→groq, model configurable, empty-key short-circuit), client classification (429/timeout/malformed/empty via monkeypatched urllib), composer parsing (valid/malformed/empty/exception/leakage/overlong), grounding (supported number passes, invented number rejected, digit-free pass), voice (taboo rejected, allowed vocab passes), personalization (brief contains owner name + taboo list + SYSTEM_PROMPT + temp 0; sparse merchant composes), customer (language/consent in brief, send_as/customer_id enforced), reply generation (send uses generation; wait/end zero calls; failure falls back), tick integration (groq body used; failure → fallback), reply integration (send with groq; delay/hostile zero calls; auto-reply generates once then backs off), number normalization.

### 19.12 Bugs fixed during Phase 3 [VERIFIED]

1. `FallbackComposer.compose_reply` did not accept the new `incoming_message` kwarg → TypeError → endpoint catch-all returned 'end' (same failure signature as §18.9-1; fixed by adding the defaulted kwarg).

### 19.13 Known limitations [RESOLVED/UNRESOLVED]

- **UNRESOLVED: live Groq generation** — pending a valid `GROQ_API_KEY` (current local key → http_403). Until then every path exercises the fallback.
- **UNRESOLVED: groq-backed simulator scenarios** — heuristic scenarios pass on the fallback path; groq-backed runs (and LLM-scored `phase2_short`/`full_evaluation`) need a working bot-side key and a judge-side key respectively.
- Known trade-off: JSON Object Mode instead of strict schema mode (model-agnostic per brief §11); numeric grounding is deterministic but conservative (any digit not in the grounding universe rejects the whole candidate).
- Leakage term list is a trade-off: conservative terms chosen to avoid natural-language false positives ("model", "system" alone are NOT in the list).

### 19.14 Deferred improvements [RECOMMENDATION — Phase 4+]

1. Smoke the groq backend live once a valid key exists; then run `sim_run.py all` + LLM-scored scenarios and tune prompts against scores.
2. Per-family prompt tuning (IPL contrarian judgment, competitor curiosity, research citation framing) against judge scores.
3. Small response cache keyed by brief-hash for stronger determinism if scores show drift.
4. Meaningful conversation IDs (meaningful names refinement) and template_params quality.
5. Wait-resume on tick (§18.12-4, still open).
6. README + real `/v1/metadata` identity values (§18.12-6, still open).

### 19.15 Exact Phase 4 starting point

1. Obtain a valid `GROQ_API_KEY` → verify with a one-call smoke (`MODEL: ... / CLIENT_LAST_ERROR: none`).
2. Run `sim_run.py all` on the groq backend (`VERA_COMPOSER=groq`); confirm intent/hostile heuristics still pass on groq wording.
3. Then Phase 4 quality work: §19.14 items 2-6, scored against judge-side key results.

---

## 20. Phase 4 — Live generation verified + quality record

**Status**: complete. Phase 4 objective (verify real Groq generation through the existing path, inspect outputs, fix what inspection exposes) done with five deterministic-layer fixes. Phase 1-3 records unchanged except the §19.10 misdiagnosis corrected below.

### 20.1 What was done [VERIFIED]

1. **Real Groq smoke via the existing app path only** (`_smoke_groq.py` — real `GroqClient` inside `GroqComposer`; no parallel implementation). Observed: `http_403` initially → root-caused → after the fix, live generation with `CLIENT_LAST_ERROR: none`.
2. **Simulator on the groq backend** (`VERA_COMPOSER=groq`, `python sim_run.py all`): warmup, auto_reply, intent, hostile — ALL PASS (observed twice: before fixes on the fallback path, after fixes again).
3. **Output inspection harness** (`_inspect_quality.py`): all 25 seed triggers, one fresh tick each (fresh store per trigger so suppression/conversation state never masks a composition), plus 7 reply-intent cases and a 3-turn auto-reply sequence. Every message captured for rubric evaluation.
4. **Rubric evaluation** of live Groq messages and fallback messages (§20.3).
5. **Five fixes applied** (§20.4), each verified (§20.5). No new dependencies; no business logic moved into the LLM (envelope/state machine stays deterministic).

### 20.2 Root-cause findings (environment + config) [VERIFIED]

- **§19.10 misdiagnosis corrected: the local key is VALID.** Reproducible UA matrix against `api.groq.com`:
  - No UA header or explicit `Python-urllib/3.14` → **HTTP 403, body `error code: 1010`** (Cloudflare browser-signature ban) on both GET `/models` and POST `/chat/completions`. The request never reached Groq auth.
  - Normal UA (`Mozilla/5.0 ...`) → GET `/models` **HTTP 200** with the same key (auth accepted); POST `/chat/completions` reaches the API (404 = model answer, not auth answer).
  - `curl.exe` (Schannel UA) → same results (200 / 404). Key never printed in any output.
- **`llama-3.3-70b-versatile` does not exist on this Groq account** — HTTP 404 `model_not_found` with valid auth ("The model ... does not exist or you do not have access to it"; deprecated model). Account model list (verified): `allam-2-7b`, `canopylabs/orpheus-*`, `meta-llama/llama-prompt-guard-2-*`, `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `openai/gpt-oss-safeguard-20b`, `qwen/qwen3.8-27b`, `whisper-large-v3(-turbo)`.
- **Working model adopted: `openai/gpt-oss-120b`** — live chat completion verified (200, content returned; ~0.6-2.8s per call, inside the 6s timeout). Config updated: `.env`, `.env.example`, `config.py` default (`GROQ_MODEL=openai/gpt-oss-120b`). Tests assert explicit model names only, so no test depended on the old default.
- **Cloudflare 1010 root cause fixed in `GroqClient`** — added a normal `User-Agent` header (one line; transport-level, not logic). Verified: smoke error changed from `http_403` to `http_404` (request now reaches Groq auth), then to live generation with the working model.
- **Rate limiting observed [UNRESOLVED, environment]** — burst usage hits **HTTP 429** (free-tier per-minute quota): 22 of 28 harness calls 429'd after the first ~5-6 succeeded. Every 429 is classified and falls back deterministically; responses stay valid/grounded (this validated the fallback at realistic failure scale, beyond unit mocks).

### 20.3 Rubric evaluation [VERIFIED]

**Live Groq messages (5-6 samples before quota exhaustion) — strong on all five dimensions:**
- `research_digest`: cites the real source ("JIDA Oct 2026") with the real digest finding; open-ended curiosity CTA. (Weakness: echoed raw digest item ID `d_2026W17_...` in prose → fixed via SYSTEM_PROMPT, §20.4-5.)
- `regulation_change`: deadline + item grounded, natural hi-en code-mix per category voice, binary CTA. (Same raw-ID weakness → fixed.)
- `recall_due` (customer-facing): customer name, due service, real last-visit date, **real slot from payload** ("Wed 5 Nov, 6pm"), binary Yes/No CTA. Textbook customer_action message.
- `perf_dip`: real metrics only (4 calls / 980 views / -0.5% calls vs prior week), one business-impact line, one fix offer, open CTA. No invented numbers (grounding check passed).
- `festival_upcoming` (salons): real festival date (31 Oct), concrete preparation step, binary CTA. (Minor: two interrogatives for one binary CTA — phrasing, not a violation.)
- Customer-facing `recall_due` correctly uses `send_as=merchant_on_behalf` with `customer_id` set; language honors `language_pref`/voice code-mix.

**Fallback messages — deterministic-layer defects exposed (fixed, §20.4):**
- Raw payload-key prose: "Metric: views. Delta pct: -0.3", "Alert id: d_2026W17_atorvastatin_recall", "Verification path: postcard_or_phone_call", "Ask template: what_service_in_demand_this_week" (trigger-fact "key: value" rendering).
- **Unsubstituted salutation placeholders**: `Hi {chef_or_owner_first_name}` (restaurants), `Hi {pharmacist_name}` (pharmacies) — the fallback only replaced `{first_name}`/`{first name}` while categories ship other tokens.
- **Audience-wrong CTA on customer-facing sends**: winback/trial/lapsed-hard messages addressed to a customer ended with "Want me to send it to them?" / "Want me to reach out to them?" (merchant-facing wording leaked into the customer audience).
- Reply misroute: off-topic "Who won the cricket match yesterday?" classified as **commitment** — the bare `"yes"` substring-matched inside "yesterday" → action-mode body for an unrelated question.
- Remaining known fallback weakness [RECOMMENDATION, not fixed]: generic trigger facts still render "key: value" style; humanization deferred (§20.7).

### 20.4 Defects found and fixed [VERIFIED]

1. **`GroqClient` User-Agent** (app/services/groq.py) — Cloudflare in front of `api.groq.com` bans the default `Python-urllib/x.y` UA (403 `error code: 1010`); added a normal UA header. This was THE blocker for all live generation (and the cause of the §19.10 misdiagnosis).
2. **Bare `"yes"` commitment false-positive** (app/core/reply_engine.py) — commitment patterns now word-boundary matched (`(?<!\w)pattern(?!\w)`); "yesterday" no longer triggers commitment. The off-topic cricket question now falls through to the on-mission redirect ("Back to the point: ...") instead of an action-mode body.
3. **Salutation placeholder substitution** (app/core/composer.py) — any `{token}` in category `salutation_examples` is replaced with `owner_first_name` (regex), covering `{first_name}`, `{chef_or_owner_first_name}`, `{pharmacist_name}`; no raw placeholder can reach a body (asserted in verification).
4. **Customer-audience CTA override** (app/core/composer.py + app/core/brief.py) — new `CUSTOMER_CTA_BY_KIND` for winback/trial/lapsed-hard; applied in `FallbackComposer.compose_proactive` (merchant_on_behalf branch) and in the Groq brief `_cta_hint` (same audience rule). Customer-facing messages now end with recipient-addressed CTAs ("Shall I set up your comeback offer?"); merchant-facing wording unchanged.
5. **Raw-identifier prohibition in SYSTEM_PROMPT** (app/core/groq_composer.py) — one added rule: never output item/digest IDs, template/payload field names, or enum values; express facts in natural language. Targets the observed `d_2026W17_...` echo in live messages.

Model/config adoption (counted above, not a defect): `GROQ_MODEL=openai/gpt-oss-120b` in `.env` + `.env.example` + `config.py` default.

### 20.5 Tests and verification [VERIFIED]

- **115/115 pytest passing after all Phase 4 fixes** (~6s; Phase 2+3 suites unchanged — no test asserted the old default model, salutation tokens, the three customer CTA questions, or bare-substring yes behavior).
- **Targeted fix verification** (`_verify_fixes.py`, fallback mode, deterministic):
  - `customer_lapsed_hard` customer-facing: body ends "Shall I set up your comeback offer?" (override applied).
  - `competitor_opened`: no `{` in body (placeholder leak impossible).
  - Off-topic cricket question: NOT commitment (no "Done — I've drafted" action-mode body); on-mission redirect instead.
- **Simulator after fixes** (`VERA_COMPOSER=groq`, `sim_run.py all`): warmup, auto_reply, intent, hostile — ALL PASS; observed auto-reply sequence send → wait → end with a live Groq Turn-1 message.
- **Live end-to-end after UA + model fix** (`_smoke_groq.py`): `MODEL=openai/gpt-oss-120b`, real generated grounded message, `CLIENT_LAST_ERROR: none`, ~1.8s.
- **Harness scale observation**: with 429s, every tick/reply still returned valid contract-compliant output (fallback validated at scale).

### 20.6 Known limitations [RESOLVED/UNRESOLVED]

- **UNRESOLVED (environment): Groq 429 rate limiting** — free-tier per-minute quota exhausts after ~5-6 rapid calls. No code change (single bounded attempt per §19.9; retries would risk the 10s budget). Fallback covers it deterministically. Mitigation options in §20.7.
- **UNRESOLVED: SYSTEM_PROMPT raw-ID fix not yet re-verified on live generation** — applied and unit-tested, but the live re-sample was quota-limited. [RECOMMENDATION] Re-verify with a spaced sampling run (§20.7).
- **UNRESOLVED: fallback "key: value" fact prose** — the deterministic safety net remains mechanical for generic trigger facts (e.g. "Competitor name: Smile Studio. Distance km: 1.3"). Grounded and contract-valid; humanization deferred (§20.7).
- **NOTE: "who" is absent from QUESTION_PATTERN** — "Who won...?" falls through to the continue/redirect branch. Behavior is acceptable (polite on-mission redirect); left as designed.
- **UNRESOLVED (unchanged): LLM-scored simulator scenarios** still need a judge-side key.
- **Trade-off unchanged**: JSON Object Mode (model-agnostic); numeric grounding conservative.

### 20.7 Deferred improvements [RECOMMENDATION — Phase 5+]

1. **Brief-hash response cache** (§19.14-3) — now has a second justification: absorbs 429 bursts and strengthens determinism.
2. **Fallback fact humanization** — map common trigger payload keys to natural phrases; drop machine keys ("verification path" → "we can verify your profile by postcard or phone call").
3. **Spaced live sampling run** — re-verify the SYSTEM_PROMPT raw-ID prohibition + collect ~20 live samples across families/categories for a fuller rubric record.
4. **Off-topic question branch** — optional gentle redirect classifier for question-intent off-topic (currently redirect-by-fallthrough).
5. **README + real `/v1/metadata` identity values** (§19.14-6, still open) and deploy + keep-alive.

### 20.8 Exact Phase 5 starting point

1. Spaced live sampling run (§20.7-3) → confirm the raw-ID prohibition on live wording.
2. Brief-hash cache (§20.7-1) → 429 resilience + determinism.
3. Fallback fact humanization (§20.7-2) → safety-net quality parity.
4. Then submission readiness: README, real metadata identity, deploy + healthz keep-alive (§20.7-5).
---

## 21. Phase 5 — Reliability + submission readiness

**Status**: partial. Fallback fact humanization implemented and verified; the `winback_eligible` audience question resolved (correction to §20.3). Live sampling harness, test-suite re-run, simulator runs, and submission-readiness items are `[UNRESOLVED]` (21.5). Phase 1–4 records unchanged except the 21.3 correction.

### 21.1 Fallback fact humanization [VERIFIED]

A deterministic humanization layer (`_humans` in `app/core/trigger_engine.py`) now renders common trigger payload fields as human phrases. Design rules:

- Known fields whose meaning is explicitly understood → human phrase with the **exact source numbers** (no invented units/dates/names/offers).
- Raw machine values → dropped from facts and grounding claims: `alert_id`, `top_item_id`, `digest_item_id`, `ask_template`, `category` (the category digest already supplies grounded items with title/source).
- Enum values → mapped (`postcard_or_phone_call` → "postcard or phone call", `summer_2026` → "the summer 2026 season", `weight_loss` → "their usual focus was weight loss", `skin_prep_program_30day` → "a 30-day skin prep program", `free_for_members` → "free for members").
- ISO dates/timestamps → natural dates (`2026-11-08` → "8 Nov 2026"), same date re-formatted, never invented.
- Unknown fields → safely ignored rather than guessed; no "key: value" fallback remains.

Observed before → after (fallback composer output, all 17 representative kinds verified):

| Trigger kind | Before | After |
|---|---|---|
| perf_dip | "Metric: calls. Delta pct: -0.5" | "Calls changed -0.5% versus the previous period in the last 7 days (baseline 12)" |
| competitor_opened | "Competitor name: Smile Studio. Distance km: 1.3" | "A nearby competitor, Smile Studio (about 1.3 km away)" + "Their offer: Dental Cleaning @ ₹199" |
| gbp_unverified | "Verification path: postcard_or_phone_call" | "The profile can be verified by postcard or phone call" + "Estimated uplift 0.3" |
| supply_alert | "Alert id: d_2026W17_atorvastatin_recall. Molecule: atorvastatin" | "An alert for atorvastatin" + "Affected batches: AT2024-1102, AT2024-1108" |
| category_seasonal | "Season: summer_2026" | "The summer 2026 season. Trending: ORS demand +40, sunscreen demand +38, antifungal demand +45" |
| renewal_due | "Days remaining: 12. Plan: Pro" | "12 days remaining on the Pro plan. Renewal amount 4999" |
| milestone_reached | "Metric: review_count. Now 145" | "Review count is now 145 (milestone 150)" |
| review_theme_emerged | "Theme: delivery_late" | "\"delivery late\" mentioned in 4 recent reviews (rising)" + common review quote |
| customer_lapsed_hard | "Days since last visit: 57" | "The last visit was 57 days ago. Their usual focus was weight loss" |
| wedding_package_followup | "Wedding date: 2026-11-08. Trial completed: 2026-03-22" | "The wedding is on 8 Nov 2026 (196 days away). The trial was completed on 22 Mar 2026" |
| festival_upcoming | "Festival: Diwali. Date: 2026-10-31" | "Diwali on 31 Oct 2026 (188 days away)" |
| cde_opportunity | "Digest item id: d_2026W17_ida_webinar. Credits: 2" | "2 credits. Free for members" |
| curious_ask_due | "Ask template: what_service_in_demand_this_week" | dropped — the grounded digest fact is used instead |

No `{placeholder}` tokens, raw item IDs, enum underscores, or "key: value" strings remain in any verified output. Facts feed both fallback prose and Groq grounding claims, so raw IDs are now excluded at the grounding layer as well (defense in depth on top of the Phase 4 SYSTEM_PROMPT prohibition).

### 21.2 Grounding-claim raw-ID fix [VERIFIED]

`regulation_change` previously rendered "item d_2026W17_..." as a fact — putting the raw digest item ID into the grounding universe (the root cause of the raw-ID echoes observed in Phase 4 live messages). The raw-ID fact is dropped; the category digest item (title + source) grounds the claim instead. The recall dedicated branch now renders the due date as a natural date [APPLIED — pending re-verification by a harness run].

### 21.3 Audience correction to §20.3 [VERIFIED]

Seed verification: `Anjali` is the **owner** of Glamour Lounge Spa & Salon (`merchants_seed.json`), and `winback_eligible` has `customer_id: None` → merchant-facing. Therefore "Hi Anjali, ... Want me to send it to them?" is **correct**: "them" = the merchant's lapsed customers; the merchant decides whether to send. §20.3's claim that winback CTAs were audience-wrong was over-generalized — only `trial_followup` and `customer_lapsed_hard` (both `customer_id` set, `send_as=merchant_on_behalf`) are customer-facing, and those now receive recipient-addressed CTAs. `CUSTOMER_CTA_BY_KIND` only fires on genuine `merchant_on_behalf` sends, so current behavior is correct.

### 21.4 Brief-cache prep [UNRESOLVED]

`app/core/groq_composer.py` has `import hashlib` and `MAX_BRIEF_CACHE_KEYS = 200` added as prep. The cache logic itself (key construction from the full brief, lookup before the API call, validated-candidates-only insertion, failure rejection) is **not yet implemented**.

### 21.5 Verification status [UNRESOLVED]

- Test-suite re-run after the 21.1–21.3 changes: **not yet executed** (115/115 is the pre-change baseline; no existing test asserts the old mechanical strings, but this must be observed, not assumed).
- Simulator on both backends (`VERA_COMPOSER=groq` and `=fallback`, `sim_run.py all`): **not yet re-run** after the humanization changes.
- Spaced live Groq sampling (raw-ID prohibition re-verification on live wording, success/429 counts): harness not yet in the repository; no live calls made in this step.

### 21.6 Exact next steps

1. Add the spaced live-sampling harness (distinct prompts, `urllib` POST to `api.groq.com/v1/chat/completions` with `GROQ_API_KEY` from env, 2s sleep between calls, skip-if-no-key) and run it; record success/429 counts and the raw-ID verification result.
2. Run `pytest -q` — expected 115/115; add focused tests for humanized facts, numeric grounding, raw-ID/placeholder leakage, and the customer CTA override.
3. Run `sim_run.py all` on both backends and record results.
4. Implement the brief-hash cache in `GroqComposer` (validated candidates only) with its focused tests.
5. Submission readiness: `/v1/metadata` inspection, README.md, deployment checks.
