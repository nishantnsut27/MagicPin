# magicpin VERA AI Challenge --- Complete Build & Submission Documentation

> **Purpose:** This document consolidates the requirements, architecture
> expectations, API contract, dataset structure, testing process,
> scoring criteria, submission requirements, constraints, and practical
> implementation guidance for the **magicpin VERA AI Challenge**.
>
> **Source basis:** Official magicpin VERA AI Challenge page and the
> screenshots supplied for this task. The official page is the
> authoritative source if anything changes.

------------------------------------------------------------------------

## 1. Challenge at a Glance

### Challenge

**Build the message engine behind VERA.**

VERA is described by magicpin as an AI assistant for merchant growth. It
helps merchants:

-   improve listings,
-   run campaigns,
-   reply faster,
-   decide what message should be sent next.

The core task is to build a deterministic message-composition system
that uses structured context rather than producing generic marketing
copy.

### Core function

The challenge describes the central logic as:

``` text
compose(category, merchant, trigger, customer?)
```

The function should determine:

1.  the next message/body,
2.  the CTA,
3.  the send-as identity,
4.  the suppression key,
5.  the rationale.

The exact public API is HTTP-based, so this composition logic must
ultimately be exposed through the required endpoints.

------------------------------------------------------------------------

# 2. What You Actually Have to Build

You are not simply building a chatbot.

You are building a **stateful merchant-engagement/message engine** that:

-   receives structured merchant/customer/category/trigger context,
-   stores the latest relevant context,
-   decides whether and what to send,
-   generates a merchant-specific message,
-   handles periodic wake-ups,
-   handles replies,
-   can adapt when new context is injected,
-   remains deterministic/stable for the same input and configuration,
-   exposes a public HTTP API.

The most important idea is:

> **Do not write a generic marketing template. Decide what signal
> matters now, then compose a grounded message around that signal.**

The official challenge emphasizes that strong entries use the actual
merchant context to determine what VERA should say next.

------------------------------------------------------------------------

# 3. What the Challenge Evaluates

The challenge evaluates decision quality, not merely language fluency.

The five scoring dimensions are:

  -----------------------------------------------------------------------
  Dimension                           What it means
  ----------------------------------- -----------------------------------
  Decision quality                    Does the bot choose the right
                                      signal/action for the current
                                      situation?

  Specificity                         Does the message use real numbers,
                                      offers, dates, and local facts from
                                      the supplied input?

  Category fit                        Does the message sound appropriate
                                      for the business category?

  Merchant fit                        Does it use the merchant's metrics,
                                      offers, and conversation history
                                      appropriately?

  Engagement compulsion               Does it give the merchant a strong
                                      reason to reply now with a
                                      low-effort next action?
  -----------------------------------------------------------------------

Each dimension is scored from **0 to 10**.

The page identifies the official local judge simulator as:

``` text
judge_simulator v1.0.0
```

The simulator uses **30 canonical test pairs**.

------------------------------------------------------------------------

# 4. The Central Design Principle

## Ground everything in received context

The challenge explicitly warns against:

-   hallucinated facts,
-   generic templates,
-   unstable responses,
-   broken endpoint behavior.

A strong message should be derived from the facts actually supplied to
the bot.

### Weak style

``` text
Hi Doctor, want to run a discount campaign today to increase sales?
```

Problems:

-   no concrete trigger,
-   no merchant-specific fact,
-   no category-specific reason,
-   generic CTA,
-   no evidence that this action is timely.

### Stronger style

The official page gives an example along the lines of:

``` text
190 people in your locality are searching for "Dental Check Up".
Should I send them a discounted check up at ₹299?
```

Why this style works:

-   concrete demand signal,
-   real/local information,
-   actual offer,
-   clear business relevance,
-   one simple CTA,
-   low-friction reply.

The goal is **specificity + relevance + actionability**, not hype.

------------------------------------------------------------------------

# 5. Context Inputs

The composer is expected to reason over four major context types.

## 5.1 Category

Category context can determine:

-   tone,
-   offer patterns,
-   seasonal moments,
-   what should be avoided,
-   what type of message is useful.

The starter dataset contains five categories:

1.  dentists
2.  salons
3.  restaurants
4.  gyms
5.  pharmacies

------------------------------------------------------------------------

## 5.2 Merchant

Merchant context can contain:

-   business identity,
-   performance signals,
-   live offers,
-   conversation history,
-   other merchant-specific facts.

The merchant is the primary target of the engagement.

The message should therefore make it obvious that the bot knows which
merchant it is talking to.

------------------------------------------------------------------------

## 5.3 Trigger

The trigger explains:

> **Why should this message be sent now?**

The challenge references trigger types such as:

-   research,
-   spike,
-   dip,
-   recall,
-   festival,
-   and other trigger events supplied by the judge.

Your system should not assume that every trigger requires the same
action.

------------------------------------------------------------------------

## 5.4 Customer

Customer context is optional.

It can be used for direct outreach and can include:

-   relationship,
-   consent,
-   status,
-   preference.

Treat customer information as conditional context. Do not invent
customer information when it is absent.

------------------------------------------------------------------------

# 6. Expected Decision Pipeline

A practical implementation should follow a pipeline similar to:

``` text
Incoming Context
      |
      v
Validate / Normalize
      |
      v
Store Latest Context by Scope + Version
      |
      v
Identify Active Trigger
      |
      v
Select Most Important Signal
      |
      v
Check Merchant + Category Fit
      |
      v
Check Suppression / Duplicate Risk
      |
      v
Decide:
   SEND / WAIT / END
      |
      v
Compose Specific Message
      |
      v
Attach CTA + Metadata
      |
      v
Return Valid JSON
```

This is an implementation recommendation. The challenge's hard
requirement is the externally visible behavior and API contract.

------------------------------------------------------------------------

# 7. Determinism

Determinism is a major requirement.

The challenge states that the bot should stay deterministic for the same
input and simulator settings.

That means:

``` text
same context
+ same trigger
+ same state
+ same configuration
= same decision/output
```

Avoid uncontrolled randomness.

If an LLM is used, make its behavior as deterministic as the chosen
provider/API permits, and put important business decisions behind
deterministic logic.

### Recommended architecture

``` text
                +----------------------+
                |   HTTP API Layer     |
                +----------+-----------+
                           |
                           v
                +----------------------+
                | Context / State      |
                | Store                |
                +----------+-----------+
                           |
                           v
                +----------------------+
                | Deterministic        |
                | Decision Engine      |
                +----------+-----------+
                           |
             +-------------+-------------+
             |                           |
             v                           v
      Rule / Signal Layer         LLM Composer
             |                           |
             +-------------+-------------+
                           |
                           v
                +----------------------+
                | Output Validator     |
                +----------------------+
                           |
                           v
                    JSON Response
```

A fully rule-based implementation is possible. An LLM-assisted
implementation is also possible. The important requirement is reliable,
grounded behavior.

------------------------------------------------------------------------

# 8. Required Public API

You submit **one public base URL**.

Example:

``` text
https://mybot.example.com
```

The judge calls these endpoints:

``` text
POST /v1/context
POST /v1/tick
POST /v1/reply
GET  /v1/healthz
GET  /v1/metadata
```

All five endpoints must be reachable from the submitted public URL.

------------------------------------------------------------------------

# 9. Endpoint 1 --- POST /v1/context

## Purpose

The judge pushes merchant/category/customer/trigger context into your
bot.

Your service should store the context so that later `/v1/tick` and
`/v1/reply` calls can use it.

The context operation is described as **idempotent by scope + version**.

### Example request

``` json
{
  "scope": "merchant",
  "context_id": "m_001_drmeera",
  "version": 3,
  "payload": {
    "identity": {},
    "performance": {},
    "offers": []
  },
  "delivered_at": "2026-04-29T10:00:00Z"
}
```

### Example response

``` json
{
  "accepted": true,
  "ack_id": "ack_abc123",
  "stored_at": "2026-04-29T10:00:00.123Z"
}
```

### Version behavior

The challenge states:

-   reposting the same version is a no-op,
-   a higher version replaces the previous version atomically.

Therefore, do not blindly overwrite context.

Conceptually:

``` text
if incoming_version == stored_version:
    no-op

if incoming_version < stored_version:
    ignore/reject according to your contract

if incoming_version > stored_version:
    atomically replace stored context
```

Keep the behavior stable and predictable.

------------------------------------------------------------------------

# 10. Endpoint 2 --- POST /v1/tick

## Purpose

The judge periodically wakes your bot.

The bot decides what should be sent at that point in time.

### Example request

``` json
{
  "now": "2026-04-29T10:30:00Z",
  "available_triggers": [
    "trg_research_digest_dentists"
  ]
}
```

### Example response

``` json
{
  "actions": [
    {
      "merchant_id": "m_001_drmeera",
      "trigger_id": "trg_research_digest_dentists",
      "body": "Dr. Meera, your CTR is 2.1% vs 3.0% South Delhi peer median. You already have Dental Cleaning @ ₹299. Want me to draft a 160-char patient message around it?",
      "cta": "open_ended",
      "suppression_key": "research:dentists:2026-W17"
    }
  ]
}
```

### Tick limit

Maximum:

``` text
20 actions per tick
```

Your implementation should never return more than the allowed number.

------------------------------------------------------------------------

# 11. Endpoint 3 --- POST /v1/reply

## Purpose

The judge simulates merchant/customer replies.

Your bot must decide how to respond.

The three valid actions shown by the challenge are:

``` text
send
wait
end
```

### Example request

``` json
{
  "conversation_id": "conv_001",
  "from_role": "merchant",
  "message": "Yes, send me the abstract",
  "turn_number": 2
}
```

### Example response

``` json
{
  "action": "send",
  "body": "Sending now — also drafted a 90-sec patient-ed WhatsApp...",
  "rationale": "Honoring accept; adding next-best-step low-friction"
}
```

### Important

The reply engine must understand conversational intent.

It should be able to handle:

-   acceptance,
-   rejection,
-   objections,
-   clarification,
-   follow-up,
-   intent transitions,
-   irrelevant/off-topic messages,
-   auto-replies.

The challenge specifically says replay testing includes replies,
objections, auto-replies, and intent handoffs.

------------------------------------------------------------------------

# 12. Endpoint 4 --- GET /v1/healthz

## Purpose

Liveness/health check.

The challenge gives an example response:

``` json
{
  "status": "ok",
  "uptime_seconds": 3600,
  "contexts_loaded": {
    "category": 5,
    "merchant": 50,
    "customer": 200,
    "trigger": 100
  }
}
```

Three consecutive health failures can disqualify a run.

Therefore:

-   keep the endpoint extremely lightweight,
-   do not call an LLM from `/healthz`,
-   do not depend on an external database for a simple liveness response
    unless necessary,
-   return quickly.

------------------------------------------------------------------------

# 13. Endpoint 5 --- GET /v1/metadata

## Purpose

Provides team/build information to the judge.

Example:

``` json
{
  "team_name": "Team Alpha",
  "team_members": [
    "Alice",
    "Bob"
  ],
  "model": "claude-opus-4-7",
  "approach": "single-prompt composer with retrieval",
  "version": "1.2.0"
}
```

You should replace the example values with your actual submission
details.

Useful fields include:

-   team name,
-   team members,
-   model,
-   approach,
-   version.

------------------------------------------------------------------------

# 14. API Contract Summary

  Endpoint         Method   Purpose
  ---------------- -------- -----------------------------------------------
  `/v1/context`    POST     Store/update structured context
  `/v1/tick`       POST     Decide what to send during a periodic wake-up
  `/v1/reply`      POST     Handle a simulated reply
  `/v1/healthz`    GET      Liveness check
  `/v1/metadata`   GET      Team/build metadata

------------------------------------------------------------------------

# 15. Technical Constraints

The challenge specifies:

  Constraint                                Limit
  -------------------------- --------------------
  Maximum response timeout             30 seconds
  Judge request rate           10 requests/second
  Context payload cap                      500 KB
  Maximum actions per tick                     20

These should be treated as hard engineering constraints.

------------------------------------------------------------------------

# 16. State Management

The bot is explicitly expected to be **stateful**.

At minimum, state should support:

### Context state

``` text
category context
merchant context
customer context
trigger context
```

### Version state

``` text
scope -> context_id -> latest version
```

### Conversation state

``` text
conversation_id
  -> previous messages
  -> current intent
  -> last action
  -> pending action
  -> suppression information
```

### Engagement state

``` text
merchant_id
  -> recent sends
  -> recent triggers
  -> suppression keys
  -> recent responses
```

A simple in-memory store may be sufficient for a challenge deployment if
the judge does not require persistence across restarts. For safer
deployment, Redis/PostgreSQL can be used, but additional infrastructure
is not inherently required by the challenge.

------------------------------------------------------------------------

# 17. Suppression Keys

The tick response includes:

``` json
"suppression_key": "research:dentists:2026-W17"
```

The purpose is to avoid repeatedly sending the same engagement.

A suppression key should represent the reason/context that should not
immediately trigger duplicate messaging.

A practical structure could be:

``` text
<trigger>:<category>:<time-window>
```

Examples:

``` text
research:dentists:2026-W17
festival:restaurants:diwali
dip:gyms:2026-W17
recall:pharmacy:customer-123
```

These are examples of a design pattern, not required literal values.

------------------------------------------------------------------------

# 18. CTA Design

The challenge emphasizes:

> one clear CTA per send.

A message should generally ask for one next action.

Examples:

``` text
Want me to draft it?
```

``` text
Should I send this offer?
```

``` text
Want me to prepare the campaign?
```

Avoid combining multiple asks:

``` text
Do you want me to draft the message, update your listing,
create a campaign, and send it to your customers?
```

That creates unnecessary friction.

------------------------------------------------------------------------

# 19. Engagement Strategy

The challenge defines engagement as the likelihood that the merchant
will **reply**, not merely read the message.

Useful levers include:

-   proof,
-   urgency,
-   curiosity,
-   one simple yes/no action.

### Proof

Use an actual metric:

``` text
Your CTR is 2.1% vs 3.0% South Delhi peer median.
```

### Urgency

Use a real time-sensitive event:

``` text
IPL match-day searches are up...
```

Only use urgency when the supplied context supports it.

### Curiosity

Create a relevant reason to continue:

``` text
I found 190 local searches for...
```

### Low-friction action

End with one clear next step:

``` text
Want me to draft it?
```

------------------------------------------------------------------------

# 20. No Hallucination Rule

This is one of the most important requirements.

Do not invent:

-   prices,
-   metrics,
-   customer counts,
-   search volumes,
-   dates,
-   offers,
-   locations,
-   customer preferences,
-   performance improvements,
-   competitor statistics,
-   campaign results.

If a fact is not in the supplied context, do not state it as fact.

Bad:

``` text
Your campaign generated 35% more bookings.
```

when no such metric exists.

Good:

``` text
Your supplied performance data shows CTR at 2.1%.
```

------------------------------------------------------------------------

# 21. Category-Aware Messaging

The five starter categories are:

``` text
dentists
salons
restaurants
gyms
pharmacies
```

The message style should adapt to the business.

## Dentists

Potential context:

-   treatment searches,
-   appointments,
-   recall,
-   patient education,
-   service offers.

Avoid inappropriate hype or unsupported medical claims.

## Salons

Potential context:

-   bridal demand,
-   seasonal events,
-   appointments,
-   beauty services,
-   offers.

## Restaurants

Potential context:

-   local demand,
-   match-day traffic,
-   corporate meals,
-   offers,
-   menu opportunities.

## Gyms

Potential context:

-   seasonal demand,
-   customer lapses,
-   membership engagement,
-   attendance,
-   offers.

## Pharmacies

Potential context:

-   refill reminders,
-   compliance-related alerts,
-   recurring needs.

The actual message must always follow the data and rules supplied by the
judge.

------------------------------------------------------------------------

# 22. Dataset Package

The starter package contains:

``` text
challenge-brief.md
challenge-testing-brief.md
engagement-design.md
engagement-research.md
dataset/
examples/
```

The package includes:

-   challenge brief,
-   testing contract,
-   dataset generator,
-   API examples,
-   scored case studies.

------------------------------------------------------------------------

# 23. Official Dataset Structure

The official package layout is:

``` text
magicpin-ai-challenge/
├── engagement-design.md
├── engagement-research.md
├── challenge-brief.md
├── challenge-testing-brief.md
├── dataset/
│   ├── categories/
│   │   ├── dentists.json
│   │   ├── salons.json
│   │   ├── restaurants.json
│   │   ├── gyms.json
│   │   └── pharmacies.json
│   ├── merchants_seed.json
│   ├── customers_seed.json
│   ├── triggers_seed.json
│   └── generate_dataset.py
└── examples/
    ├── api-call-examples.md
    └── case-studies.md
```

------------------------------------------------------------------------

# 24. Dataset Sizes

The starter package states:

### Categories

``` text
5
```

### Merchant seeds

``` text
10 seeds
```

expanded to:

``` text
50 merchants
```

### Customer seeds

``` text
15 seeds
```

expanded to:

``` text
200 customers
```

### Trigger seeds

``` text
25 seeds
```

expanded to:

``` text
100 triggers
```

### Canonical test pairs

``` text
30
```

------------------------------------------------------------------------

# 25. Dataset Generation

After extracting the package, run:

``` bash
python3 dataset/generate_dataset.py --seed-dir dataset --out expanded
```

The generated base dataset contains:

``` text
50 merchants
200 customers
100 triggers
30 canonical test pairs
```

The challenge states that all teams use the same seed and therefore get
the same expanded base dataset.

------------------------------------------------------------------------

# 26. Canonical Case Anchors

The package contains 10 sample case anchors.

They cover:

### Dentists

-   research digest
-   recall reminder

### Salons

-   bridal follow-up
-   curious ask

### Restaurants

-   IPL match day
-   corporate thali planning

### Gyms

-   seasonal dip reframe
-   customer lapse winback

### Pharmacies

-   compliance alert
-   chronic refill reminder

These cases are useful for understanding expected reasoning patterns,
but the real judge does not simply replay these cases unchanged.

------------------------------------------------------------------------

# 27. Local Judge Simulator

The challenge provides an official local judge simulator.

It:

-   validates endpoint behavior,
-   evaluates the submitted bot URL,
-   runs the scoring logic,
-   scores all five rubric dimensions,
-   produces output in a single run.

Before running it, the page instructs you to configure:

``` text
LLM_PROVIDER
LLM_API_KEY
BOT_URL
```

Then run:

``` bash
python judge_simulator.py
```

The simulator is a development tool.

------------------------------------------------------------------------

# 28. Simulator vs Real Judge

This distinction is critical.

## Simulator

The simulator uses:

``` text
30 canonical test pairs
```

These are visible to you.

## Real judge

The real evaluation uses the same scoring logic but injects **fresh
scenarios**.

The judge may introduce:

-   new digest items,
-   metric changes,
-   new triggers,
-   surprise customer scopes,
-   replies you have not seen.

Therefore:

> Do not hard-code answers for the 30 canonical cases.

The simulator is for development confidence.

The real harness determines the score.

------------------------------------------------------------------------

# 29. Official Testing Flow

The challenge shows five major stages.

## Stage 1 --- Warmup

The judge performs:

-   health checks,
-   metadata checks,
-   base context loading.

Base context includes:

-   categories,
-   merchants,
-   customers.

------------------------------------------------------------------------

## Stage 2 --- Test Window

Duration:

``` text
60 simulated minutes
```

Every:

``` text
5 minutes
```

the judge pushes updates and calls:

``` text
/v1/tick
```

------------------------------------------------------------------------

## Stage 3 --- Adaptive Injection

Fresh context can arrive during the test:

-   fresh digest items,
-   metric shifts,
-   new triggers,
-   surprise customer scopes.

This tests whether your system adapts instead of relying on a fixed
script.

------------------------------------------------------------------------

## Stage 4 --- Replay Test

The top candidates/bots are replay-tested on scenarios involving:

-   auto-replies,
-   intent transitions,
-   objections,
-   hostile/off-topic scenarios.

Your reply engine therefore matters significantly.

------------------------------------------------------------------------

## Stage 5 --- Score Report

The challenge states that teams receive:

-   message scores,
-   logs,
-   transcripts,
-   timeline,
-   judge rationale.

------------------------------------------------------------------------

# 30. Submission Process

The official submission process is four steps.

## Step 1 --- Download the challenge pack

Get the starter ZIP and understand:

-   context format,
-   dataset,
-   examples,
-   test contract.

------------------------------------------------------------------------

## Step 2 --- Build a working message engine

Start with a clear end-to-end flow.

At minimum, get:

``` text
context -> state
state + trigger -> decision
decision -> message
message -> valid API response
```

working before optimizing.

------------------------------------------------------------------------

## Step 3 --- Deploy the bot

Submit one public base URL.

Example:

``` text
https://mybot.example.com
```

The judge must be able to call:

``` text
POST /v1/context
POST /v1/tick
POST /v1/reply
GET  /v1/healthz
GET  /v1/metadata
```

------------------------------------------------------------------------

## Step 4 --- Submit final entry

The submission form shown on the challenge page requests:

-   full name,
-   email,
-   phone number,
-   submission URL,
-   optional LinkedIn URL.

Required fields must be valid before submission.

------------------------------------------------------------------------

# 31. Deployment Requirements

The challenge allows hosting the bot on **any cloud provider**.

The key requirement is:

> The submitted public URL must expose all required endpoints.

A practical deployment could be:

``` text
FastAPI / Flask / Node.js
        |
        v
Cloud deployment
        |
        v
Public HTTPS URL
```

Possible hosting choices include any provider that reliably exposes a
public HTTPS service and can stay alive during evaluation.

Do not select infrastructure merely because it is popular. The important
properties are:

-   public reachability,
-   low latency,
-   stable uptime,
-   correct routes,
-   sufficient memory,
-   predictable environment variables.

------------------------------------------------------------------------

# 32. Recommended Project Structure

The challenge does not force a specific implementation repository
layout. A clean implementation could look like:

``` text
vera-ai-challenge/
│
├── app/
│   ├── main.py
│   │
│   ├── api/
│   │   ├── context.py
│   │   ├── tick.py
│   │   ├── reply.py
│   │   ├── health.py
│   │   └── metadata.py
│   │
│   ├── core/
│   │   ├── decision_engine.py
│   │   ├── message_composer.py
│   │   ├── trigger_engine.py
│   │   ├── suppression.py
│   │   └── validators.py
│   │
│   ├── state/
│   │   ├── context_store.py
│   │   └── conversation_store.py
│   │
│   ├── models/
│   │   ├── context.py
│   │   ├── tick.py
│   │   ├── reply.py
│   │   └── output.py
│   │
│   └── services/
│       └── llm.py
│
├── tests/
│   ├── test_context.py
│   ├── test_tick.py
│   ├── test_reply.py
│   ├── test_determinism.py
│   └── test_suppression.py
│
├── requirements.txt
├── .env.example
├── README.md
└── Dockerfile
```

This is a **recommended implementation structure**, not the official
required structure.

------------------------------------------------------------------------

# 33. Recommended Internal Architecture

## Layer 1 --- API

Responsible only for:

-   parsing requests,
-   validation,
-   invoking services,
-   returning correct JSON.

Do not put complicated decision logic directly into route handlers.

------------------------------------------------------------------------

## Layer 2 --- Context Store

Responsible for:

-   storing contexts,
-   version management,
-   scope management,
-   atomic replacement,
-   retrieving active context.

------------------------------------------------------------------------

## Layer 3 --- Trigger Engine

Responsible for:

-   identifying active triggers,
-   ordering competing triggers,
-   determining whether a trigger is actionable.

------------------------------------------------------------------------

## Layer 4 --- Decision Engine

This is the core.

It should answer:

``` text
What is the most important thing Vera should do now?
```

For example:

``` text
Trigger:
research demand spike

Merchant:
CTR below peer benchmark
existing offer available

Decision:
Use research signal + existing offer

Action:
send message
```

------------------------------------------------------------------------

## Layer 5 --- Message Composer

Converts the selected decision into:

``` text
body
cta
send-as
suppression_key
rationale
```

The composer should use only supplied facts.

------------------------------------------------------------------------

## Layer 6 --- Output Validator

Before returning the response, validate:

-   required fields,
-   valid action names,
-   maximum actions,
-   message types,
-   no malformed JSON,
-   no missing IDs.

------------------------------------------------------------------------

# 34. LLM Usage --- Recommended Pattern

An LLM can be used as a **language realization layer** rather than the
only decision-maker.

Recommended:

``` text
Structured Context
      |
      v
Deterministic Signal Selection
      |
      v
Decision Object
      |
      v
LLM
      |
      v
Message
      |
      v
Validator
```

For example:

``` json
{
  "decision": "USE_RESEARCH_DEMAND",
  "reason": "Local demand signal is materially relevant",
  "merchant_fact": "CTR 2.1%",
  "benchmark": "3.0%",
  "offer": "Dental Cleaning ₹299",
  "cta": "ask_to_draft_message"
}
```

Then the LLM only converts the decision into natural language.

This reduces hallucination risk.

------------------------------------------------------------------------

# 35. Alternative Fully Deterministic Architecture

You can also avoid an LLM entirely.

Example:

``` text
Trigger priority
       |
       v
Signal scoring
       |
       v
Template selection
       |
       v
Fact insertion
       |
       v
CTA selection
```

This can be extremely stable.

However, generic templates can become repetitive, so category-aware
composition and strong decision logic remain important.

------------------------------------------------------------------------

# 36. Trigger Prioritization

When multiple triggers are available, do not simply iterate through
them.

Create a deterministic priority system.

Example:

``` text
critical / compliance
        >
strong customer intent
        >
high-value demand signal
        >
performance issue
        >
seasonal opportunity
        >
generic engagement
```

This exact ordering is only an implementation example.

The actual priority should be derived from the supplied challenge
context and business logic.

------------------------------------------------------------------------

# 37. Signal Selection

A useful internal representation is:

``` text
Signal
├── source
├── type
├── strength
├── freshness
├── merchant_relevance
├── category_relevance
├── actionability
└── expiration
```

Then calculate a deterministic score.

Example conceptual formula:

``` text
priority =
    trigger_strength
  + merchant_relevance
  + category_relevance
  + freshness
  + actionability
```

Do not expose this formula as an official challenge rule. It is an
implementation strategy.

------------------------------------------------------------------------

# 38. Message Construction

A strong message can follow:

``` text
[Merchant identity]
+
[important context signal]
+
[specific merchant fact]
+
[relevant action]
+
[one CTA]
```

Example structure:

``` text
Dr. Meera, [signal].
Your [metric] is [value] vs [benchmark].
You already have [offer].
Want me to [one action]?
```

The actual values must come from context.

------------------------------------------------------------------------

# 39. Avoid Over-Messaging

The system should not send something merely because a trigger exists.

Before sending, consider:

``` text
Is this useful?
Is it timely?
Is it specific?
Has this already been sent?
Would the merchant reasonably reply?
```

If the answer is no, returning no action or waiting can be better than
sending a weak message.

------------------------------------------------------------------------

# 40. Reply Decision Logic

A useful reply classifier can identify:

``` text
ACCEPT
REJECT
QUESTION
OBJECTION
DELAY
CONFIRMATION
OFF_TOPIC
AUTO_REPLY
UNKNOWN
```

Then map it to:

``` text
send
wait
end
```

Example:

``` text
"Yes, send it."
    -> send

"Not now."
    -> wait

"Stop messaging me."
    -> end

"How much does this cost?"
    -> send clarification

"Out of office until Monday."
    -> wait
```

These are implementation examples.

------------------------------------------------------------------------

# 41. Conversation Memory

Maintain enough state to avoid losing the thread.

Example:

``` json
{
  "conversation_id": "conv_001",
  "merchant_id": "m_001_drmeera",
  "last_trigger": "research_digest",
  "last_message": "...",
  "last_cta": "draft_message",
  "turn_number": 2,
  "status": "active"
}
```

Do not let unrelated context overwrite a conversation.

------------------------------------------------------------------------

# 42. Fresh Context Handling

The real judge can inject new facts after submission.

Therefore:

### Do

``` text
replace/update context
recompute decisions
use newest version
```

### Do not

``` text
hard-code original dataset answers
ignore new context
continue using stale metrics
assume fixed triggers
```

The challenge explicitly says the real harness tests adaptability and
grounding.

------------------------------------------------------------------------

# 43. Payload Size and Performance

Maximum context payload:

``` text
500 KB
```

Maximum response time:

``` text
30 seconds
```

Judge rate:

``` text
10 requests/sec
```

Therefore:

-   avoid unnecessary external API calls,
-   cache static category data,
-   avoid repeated database queries,
-   keep `/healthz` lightweight,
-   use connection pooling,
-   avoid sequential LLM calls where one is sufficient,
-   validate inputs quickly.

------------------------------------------------------------------------

# 44. Reliability Checklist

Before submission:

### API

-   [ ] `/v1/context` works
-   [ ] `/v1/tick` works
-   [ ] `/v1/reply` works
-   [ ] `/v1/healthz` works
-   [ ] `/v1/metadata` works

### JSON

-   [ ] every response is valid JSON
-   [ ] required fields are present
-   [ ] action values are valid
-   [ ] no accidental debug output contaminates JSON

### State

-   [ ] context is stored
-   [ ] versions work
-   [ ] duplicate context is idempotent
-   [ ] conversations are stateful
-   [ ] suppression works

### Performance

-   [ ] responses stay below 30 seconds
-   [ ] payload stays below 500 KB
-   [ ] tick returns no more than 20 actions
-   [ ] service handles 10 requests/sec from judge

### Quality

-   [ ] no hallucinated facts
-   [ ] messages use real merchant facts
-   [ ] category context matters
-   [ ] triggers affect decisions
-   [ ] one CTA per send
-   [ ] messages are not generic

------------------------------------------------------------------------

# 45. Local Testing Plan

## Test 1 --- Health

``` bash
curl https://YOUR_URL/v1/healthz
```

Expected:

``` json
{
  "status": "ok"
}
```

with the additional metadata fields supported by your implementation.

------------------------------------------------------------------------

## Test 2 --- Metadata

``` bash
curl https://YOUR_URL/v1/metadata
```

Verify:

-   team name,
-   members,
-   model,
-   approach,
-   version.

------------------------------------------------------------------------

## Test 3 --- Context

Send the official-style context payload.

Then verify:

-   response is 200,
-   context is stored,
-   same version does not create duplicate state,
-   newer version replaces old context.

------------------------------------------------------------------------

## Test 4 --- Tick

Send:

``` text
/v1/tick
```

with an active trigger.

Verify:

-   correct merchant ID,
-   trigger ID,
-   message body,
-   CTA,
-   suppression key.

------------------------------------------------------------------------

## Test 5 --- Reply

Send:

``` text
/v1/reply
```

with:

``` text
Yes
```

Then test:

``` text
No
```

``` text
Not now
```

``` text
How much?
```

``` text
Stop
```

``` text
irrelevant/off-topic message
```

------------------------------------------------------------------------

# 46. Determinism Test

Run exactly the same request multiple times.

Example:

``` text
request A
request A
request A
```

Expected:

``` text
same decision
same relevant output
same behavior
```

If an LLM is involved and output variation is possible, normalize or
constrain generation sufficiently to meet the challenge's determinism
expectation.

------------------------------------------------------------------------

# 47. Fresh-Context Test

Test:

``` text
Version 1
   |
   v
merchant CTR = 2.1%

Version 2
   |
   v
merchant CTR = 4.2%
```

The second decision should use version 2.

This is particularly important because the real judge injects updated
context.

------------------------------------------------------------------------

# 48. Suppression Test

Send the same trigger twice.

Example:

``` text
research:dentists:2026-W17
```

The second tick should not blindly produce the same engagement if your
suppression policy says the message is already handled.

------------------------------------------------------------------------

# 49. Reply/Intent Test

Test transitions such as:

``` text
bot -> offer
merchant -> yes
bot -> next action
merchant -> objection
bot -> clarification
merchant -> accept
bot -> send
```

Also test:

``` text
merchant -> no
merchant -> later
merchant -> unrelated question
merchant -> stop
```

------------------------------------------------------------------------

# 50. What Can Cause Quick Rejection

The official FAQ specifically identifies:

1.  hallucinated facts,
2.  generic templates,
3.  unstable responses,
4.  broken endpoint behavior.

Treat these as high-priority failure modes.

------------------------------------------------------------------------

# 51. What Makes a Strong Submission

The challenge describes strong submissions as having:

-   specific merchant-aware messaging,
-   sharp decision logic,
-   consistent behavior across judge scenarios.

The key is not to maximize message length.

It is to maximize:

``` text
context relevance
+
specificity
+
timeliness
+
actionability
+
reliability
```

------------------------------------------------------------------------

# 52. Message Length

The FAQ states there is **no hard reply-length cap**.

Therefore:

-   do not artificially make every message extremely short,
-   do not make messages long merely to appear intelligent,
-   choose a length appropriate to the context.

Links should be included only when they add real value for the merchant.

------------------------------------------------------------------------

# 53. Past AI Experience

Past AI experience is not required.

The FAQ says the challenge evaluates:

-   output quality,
-   reasoning quality,

rather than years of experience.

This means implementation quality and behavior matter more than simply
listing AI technologies.

------------------------------------------------------------------------

# 54. Multiple Submissions

Multiple submissions are allowed.

However:

> More submissions do not compensate for weak core logic.

Treat each submission as a quality evaluation of the bot.

------------------------------------------------------------------------

# 55. Eligibility

The FAQ states:

-   solo applications only,
-   students are welcome,
-   working professionals are welcome,
-   the full-time role is based out of the Gurgaon office,
-   before a final offer, magicpin says it will verify that the
    applicant actually did the work.

------------------------------------------------------------------------

# 56. What Happens After Submission

After submission:

-   keep the bot live,
-   keep the public URL reachable,
-   the judge harness runs scoring on fresh scenarios,
-   selected candidates hear from the team after evaluation.

Therefore, do not shut down the deployment immediately after submitting.

------------------------------------------------------------------------

# 57. Role / Opportunity Context

The challenge page describes the challenge as a way to apply to build
VERA and states that the challenge can lead to:

-   a full-time offer, or
-   an internship that can convert into a full-time offer.

The challenge is therefore both a technical evaluation and an
engineering/product exercise.

------------------------------------------------------------------------

# 58. Suggested Implementation Stack

The challenge does not mandate a programming language.

A practical stack could be:

### Backend

``` text
Python
FastAPI
Pydantic
```

### State

For a simple version:

``` text
in-memory dictionaries
```

For stronger production-style behavior:

``` text
Redis
```

or:

``` text
PostgreSQL
```

### LLM

Optional.

If used:

``` text
LLM API
+
strict structured output
+
deterministic decision layer
```

### Deployment

Any reliable public cloud provider.

### Testing

``` text
pytest
curl
official judge_simulator
```

Again, these are recommendations, not official mandatory technologies.

------------------------------------------------------------------------

# 59. Minimal Viable Implementation

If building from zero, implement in this order.

## Phase 1 --- API skeleton

Create:

``` text
/v1/context
/v1/tick
/v1/reply
/v1/healthz
/v1/metadata
```

------------------------------------------------------------------------

## Phase 2 --- Context store

Implement:

``` text
category
merchant
customer
trigger
```

and versioning.

------------------------------------------------------------------------

## Phase 3 --- Tick decision

Implement:

``` text
trigger -> signal selection -> action
```

------------------------------------------------------------------------

## Phase 4 --- Message composer

Implement:

``` text
facts -> message + CTA + suppression key
```

------------------------------------------------------------------------

## Phase 5 --- Reply engine

Implement:

``` text
reply -> send / wait / end
```

------------------------------------------------------------------------

## Phase 6 --- Suppression

Prevent duplicate engagement.

------------------------------------------------------------------------

## Phase 7 --- Determinism

Run identical inputs repeatedly.

------------------------------------------------------------------------

## Phase 8 --- Simulator

Run:

``` bash
python judge_simulator.py
```

Fix failures.

------------------------------------------------------------------------

## Phase 9 --- Adaptive tests

Modify context after initial tests and ensure the bot reacts to the new
facts.

------------------------------------------------------------------------

## Phase 10 --- Deploy

Expose a public HTTPS base URL.

------------------------------------------------------------------------

## Phase 11 --- Final smoke test

Run every endpoint against the deployed URL.

------------------------------------------------------------------------

# 60. Recommended Environment Variables

A practical deployment can use:

``` env
LLM_PROVIDER=
LLM_API_KEY=
BOT_URL=
APP_ENV=production
LOG_LEVEL=INFO
```

If using a database:

``` env
DATABASE_URL=
```

If using Redis:

``` env
REDIS_URL=
```

Do not commit real API keys to GitHub.

------------------------------------------------------------------------

# 61. Recommended README

The challenge states that a one-page `README.md` can explain:

-   approach,
-   model choice,
-   tradeoffs.

A useful README structure:

``` text
# VERA AI Challenge

## Overview
What the bot does.

## Architecture
Short architecture diagram.

## Decision Engine
How triggers and merchant context are selected.

## Message Generation
How messages are grounded.

## State
How context and conversations are stored.

## Model
Which model is used and why.

## Determinism
How stable behavior is maintained.

## Testing
How the simulator was used.

## Deployment
Public endpoint information.

## Tradeoffs
Why the architecture was chosen.
```

------------------------------------------------------------------------

# 62. Recommended Logs

Log internally:

``` text
request_id
timestamp
endpoint
merchant_id
context_id
context_version
trigger_id
decision
suppression_key
response_time
action
```

For `/v1/reply`, also log:

``` text
conversation_id
turn_number
detected_intent
previous_action
new_action
```

Do not log sensitive information unnecessarily.

------------------------------------------------------------------------

# 63. Observability

At minimum monitor:

``` text
request count
error count
latency
health failures
LLM failures
invalid output count
```

Useful metrics:

``` text
p50 latency
p95 latency
p99 latency
```

If an LLM fails, your system should ideally degrade gracefully rather
than returning malformed JSON.

------------------------------------------------------------------------

# 64. Failure Handling

A robust service should handle:

### Missing context

Return a valid error or safe response rather than hallucinating.

### Unknown trigger

Do not invent what the trigger means.

### Unknown customer

Do not fabricate customer information.

### LLM timeout

Use deterministic fallback logic if available.

### Invalid LLM output

Validate and retry or fall back.

### Duplicate context

Handle idempotently.

### Old version

Do not overwrite newer context.

------------------------------------------------------------------------

# 65. Security Basics

Even though this is a challenge, use standard security practices.

-   Keep API keys in environment variables.
-   Do not commit secrets.
-   Validate JSON input.
-   Set request size limits.
-   Avoid arbitrary code execution.
-   Escape/log safely.
-   Do not expose internal stack traces.
-   Keep administrative/debug endpoints disabled in production.

------------------------------------------------------------------------

# 66. Final Pre-Submission Checklist

## Challenge understanding

-   [ ] I understand that the task is a message engine, not a generic
    chatbot.
-   [ ] I understand the four context categories: category, merchant,
    trigger, customer.
-   [ ] I understand that the real judge injects unseen scenarios.

## API

-   [ ] `/v1/context`
-   [ ] `/v1/tick`
-   [ ] `/v1/reply`
-   [ ] `/v1/healthz`
-   [ ] `/v1/metadata`

## Context

-   [ ] versioning
-   [ ] idempotency
-   [ ] atomic replacement
-   [ ] category state
-   [ ] merchant state
-   [ ] customer state
-   [ ] trigger state

## Decision quality

-   [ ] trigger-aware
-   [ ] merchant-aware
-   [ ] category-aware
-   [ ] customer-aware when available
-   [ ] suppression-aware
-   [ ] one clear action

## Message quality

-   [ ] specific facts
-   [ ] real numbers where supplied
-   [ ] real offers where supplied
-   [ ] relevant timing
-   [ ] no hallucination
-   [ ] one clear CTA
-   [ ] low-friction response

## Reply handling

-   [ ] accept
-   [ ] reject
-   [ ] question
-   [ ] objection
-   [ ] delay
-   [ ] off-topic
-   [ ] auto-reply
-   [ ] intent transition

## Reliability

-   [ ] deterministic
-   [ ] \<30s response
-   [ ] \<=500 KB context
-   [ ] \<=20 tick actions
-   [ ] handles 10 req/sec
-   [ ] health endpoint reliable

## Testing

-   [ ] local API tests
-   [ ] deterministic repeat tests
-   [ ] context version tests
-   [ ] suppression tests
-   [ ] reply tests
-   [ ] official simulator
-   [ ] fresh-context tests
-   [ ] deployed endpoint tests

## Deployment

-   [ ] public HTTPS URL
-   [ ] all five endpoints exposed
-   [ ] bot remains live after submission
-   [ ] secrets stored securely
-   [ ] logs/monitoring enabled

------------------------------------------------------------------------

# 67. The Most Important Rules to Remember

If the entire challenge is reduced to a short checklist, remember these:

### 1. Build the message engine, not a generic chatbot.

``` text
context -> decision -> useful message
```

### 2. Ground every claim.

``` text
No context -> No claim
```

### 3. Use merchant-specific information.

``` text
metric
offer
location
trigger
conversation
```

only when actually provided.

### 4. One message should have one clear CTA.

``` text
one reason to reply
+
one next action
```

### 5. Keep the system deterministic.

Do not rely on random behavior.

### 6. Handle state correctly.

Especially:

``` text
scope + context_id + version
```

### 7. Handle unseen context.

The real judge will not be limited to the visible 30 canonical pairs.

### 8. Make the API boring and reliable.

Correct JSON and stable endpoints are mandatory.

### 9. Test the conversation layer.

The replay test includes:

``` text
replies
objections
auto-replies
intent transitions
hostile/off-topic scenarios
```

### 10. Keep the bot live after submission.

The judge may evaluate it after submission.

------------------------------------------------------------------------

# 68. Official Challenge Reference

**Challenge:** magicpin VERA AI Challenge --- Build Vera Better

The official challenge page is the source of truth for:

-   current submission status,
-   challenge package,
-   exact API contract,
-   simulator,
-   scoring behavior,
-   FAQs,
-   submission requirements.

If the website changes, update this document against the latest official
page.
