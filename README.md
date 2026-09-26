# Vera engagement engine

Magicpin Vera AI Challenge submission by **Nishant Raj**.
Contact: **nishant.raj.ug23@nsut.ac.in**.

Vera turns pushed category, merchant, customer and trigger context into a decision and a grounded message. FastAPI exposes the challenge HTTP contract. Deterministic engines control audience, consent, trigger ranking, CTA, send/wait/end, conversation limits and suppression. Groq (`openai/gpt-oss-120b`) composes language; rejected, unavailable or slow generations use a deterministic fallback.

## Problem and solution

The challenge asks for an assistant that knows whether to engage, what fact makes the message relevant now, and how to continue when a merchant or customer replies. Category context supplies voice and knowledge; merchant context supplies business state; customer context supplies relationship, preferences and consent; the trigger supplies the event.

We combine a versioned context store, deterministic decision rules, a grounded composer and conversation memory. The service returns message proposals to the judge; actual WhatsApp delivery, booking and campaign execution are outside this implementation.

```text
HTTP context push -> versioned context store
tick/reply -> resolve context + deterministic decision -> isolated message brief
          -> Groq / fallback -> validation -> recheck state -> response + history
```

The orchestration service uses short locks for state transitions and releases them during generation. Context updates and teardown invalidate work in progress. The provider has one in-flight request, a 6-second maximum wait and a 60-second cooldown after HTTP 429; ticks share an 8-second generation budget. Cache entries are validated proactive candidates only, bounded to 200 and cleared on context changes/teardown. No database, agent framework or external execution tool is needed.

## Run

Use Python 3.14 (verified with 3.14.6). From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:VERA_COMPOSER = "fallback" # offline, deterministic
.\.venv\Scripts\python.exe run.py
```

Linux/macOS:

```bash
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
VERA_COMPOSER=fallback python run.py
```

For Groq, set `VERA_COMPOSER=groq` and `GROQ_API_KEY` in the process/hosting environment. Keep `GROQ_MODEL=openai/gpt-oss-120b`. `.env.example` lists nonsecret defaults; the optional local `.env` is ignored by Git and excluded from Docker. Process variables override `.env`. Never put a key in source, documentation or an image. Without a key, the service reports and uses the fallback backend.

## Configuration

| Variable | Purpose / default |
|---|---|
| `VERA_COMPOSER` | `fallback` or `groq`; code default is `fallback`. |
| `GROQ_API_KEY` | Secret required for Groq; missing key selects fallback. |
| `GROQ_MODEL` | Keep `openai/gpt-oss-120b`. |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1`. |
| `GROQ_TIMEOUT_SECONDS` | `6.0`; greater than zero and at most six. |
| `PORT` / `VERA_PORT` | `PORT` overrides `VERA_PORT`; default is 8000. |
| `VERA_HOST` | `0.0.0.0`. |
| `VERA_MAX_ACTIONS_PER_TICK` | 20; supported range 1–20. |
| `VERA_TEAM_NAME`, `VERA_TEAM_MEMBERS` | Real team name and comma-separated member names. |
| `VERA_CONTACT_EMAIL` | Real submission contact. |
| `VERA_SUBMITTED_AT` | Actual submission timestamp in UTC ISO 8601 format. |

## HTTP API

| Endpoint | Purpose |
|---|---|
| `POST /v1/context` | Four scopes; newer versions replace, equal versions acknowledge without changing data, older versions return 409 |
| `POST /v1/tick` | Ranked eligible actions, at most 20; supplied `now` controls expiry |
| `POST /v1/reply` | Stateful merchant/customer reply: send, wait or end |
| `GET /v1/healthz` | Lightweight liveness and context counts |
| `GET /v1/metadata` | Team identity and actual composer/model |
| `POST /v1/teardown` | Wipe contexts, conversations, suppression and cache |

All endpoints use JSON. A context request supplies `scope`, `context_id`, `version`, full-object `payload` and `delivered_at`. Accepted pushes return `accepted`, `ack_id` and `stored_at`. Valid scopes are `category`, `merchant`, `customer` and `trigger`. Invalid request types/timestamps return 400; older context versions return 409. Supply timezone-bearing ISO timestamps.

Tick requests supply `now` and `available_triggers`, a list of previously pushed trigger context IDs. The judge normally advances time in five-minute simulated steps. We use that clock for expiry; no background scheduler is required. Repeated triggers, opt-outs and open conversations suppress outreach. Empty `actions` is a valid result.

Tick actions include `conversation_id`, `merchant_id`, `customer_id`, `send_as`, `trigger_id`, `template_name`, `template_params`, `body`, `cta`, `suppression_key` and `rationale`. Each starts a new conversation. Merchant-facing actions use `vera`; customer-facing actions use `merchant_on_behalf` and require matching customer context and consent.

Reply requests supply `conversation_id`, `merchant_id`, optional `customer_id`, `from_role`, `message`, `received_at` and `turn_number`. The response is one of:

```json
{"action":"send","body":"<grounded reply>","cta":"none","rationale":"<reason>"}
```

```json
{"action":"wait","wait_seconds":1800,"rationale":"<reason>"}
```

```json
{"action":"end","rationale":"<reason>"}
```

Accepting a proposal advances to a draft or concrete next step. Delays back off; refusals, opt-outs and the turn budget can end the conversation. A wait does not schedule an automatic future send. Replies continue existing conversations; ticks use new IDs.

## Verify

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:VERA_COMPOSER = 'fallback'
.\.venv\Scripts\python.exe -m pytest -q
```

With the application running locally:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/v1/healthz
Invoke-RestMethod http://127.0.0.1:8000/v1/metadata
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/tick -ContentType 'application/json' -Body '{"now":"2026-04-26T10:05:00Z","available_triggers":[]}'
```

Expect health `status: "ok"`, seven metadata fields and `{"actions":[]}` for the empty tick. Health does not call Groq or prove model availability. Metadata reports the selected backend/model rather than success of the latest generation.

The final local audit checked all six endpoints, both audiences, repeated-tick suppression, send/wait/end, templates, fallback failures, language handling, port precedence and teardown. Installed dependencies passed `pip check`. No live Groq calls were made for that audit. Existing simulator tools remain available for optional local checks; heuristic simulator results are not measured live LLM quality.

## Deploy and submit

Install `requirements.txt` and start `python run.py`, or build `docker build -t vera .` and run `docker run --rm -p 8000:8000 -e GROQ_API_KEY -e VERA_SUBMITTED_AT vera` with those variables set in the host environment. `PORT` overrides `VERA_PORT` (default 8000). Configure public HTTPS routing and health path `/v1/healthz` in the host. **Use exactly one worker and one instance; disable reload, autoscaling and restarts during a judge run.** In-memory state is intentionally not shared or persisted.

Set the forwarded variables in the host environment before running Docker and configure real team/contact metadata. Submit the public base URL without `/v1`. Set `VERA_SUBMITTED_AT` to the actual submission UTC timestamp. Confirm metadata, context/tick/reply and teardown against the public URL before submitting; never call teardown during evaluation.

Clean installation, Docker build/run, public reachability, hosted uptime/load, current live Groq access/output quality and submission-portal completion remain **UNVERIFIED** in the final audit. No external deployment success is claimed.

If the service is unreachable, check host binding, port and routing. If a tick is empty, check pushed IDs, simulated expiry, consent, suppression and available safe facts. If metadata reports fallback, check composer mode and whether a key was supplied before startup.

The challenge endpoints are unauthenticated as specified; host access controls must preserve judge access. State grows with unique contexts/conversations until teardown. Numeric/date, taboo, ID, placeholder, URL and execution-claim filters reject known unsafe outputs; lexical validation does not prove all natural-language claims or prevent every prompt injection. Unsupported interpretations should fall back or be suppressed.

Hindi/Hinglish preferences receive code-mixed fallback wording; an explicit English customer preference overrides merchant languages. Regional preferences such as Kannada/Tamil/Telugu code-mix are passed to Groq but currently receive English fallback. Reply intents and delay durations use rules rather than a general language/calendar interpreter.

## Local learning material

The development workspace includes explanatory documents and six PNG diagrams in `images/`. Open `images/index.html` locally to browse the architecture, context model, tick lifecycle, reply decisions, grounding/fallback and deployment blueprint. The PNGs can be used directly in study notes or presentations.

These learning assets and all Markdown files except this root README are excluded by `.gitignore` and kept locally. The application does not import them. This README contains the essential setup and API instructions without depending on those local documents. Ignore rules do not remove files that were already tracked.
