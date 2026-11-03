# Backend engineering decisions

## Language and framework

| Choice | Why | Alternatives and when they'd win |
| --- | --- | --- |
| **Python 3.12** | Team expertise; Google's GenAI SDK is first-class in Python; NumPy for audio | Go or Rust for raw throughput on audio workers; Node.js if the team were JavaScript-first. Our load test shows Python is not the bottleneck at pilot scale (~30 calls per core). |
| **FastAPI + Uvicorn (asyncio)** | Async I/O suits many waiting connections (calls, model streams, HTTP); Pydantic validation; generated OpenAPI | Django (batteries, heavier); Flask (sync by default) |
| **asyncio for audio** | A call is mostly waiting (20 ms timers, network). One event loop handles dozens of calls without threads. | Threads (more memory, GIL contention); separate processes per call (heavy) |
| **Pydantic, `extra="forbid"`** | Contracts reject unknown fields, so mismatches fail loudly | Loose JSON (silent drift) |

**The GIL and why we run several workers.** CPython runs one thread of Python bytecode at a time, so one process uses at most about one core. We scale by running **N worker processes**: each is its own AudioSocket port and container, and Asterisk spreads calls across them. Each call is one TCP connection, so it stays on one worker. That gives "sticky" routing for free, with no shared session store.

## Database: PostgreSQL for everything

| Need | How Postgres does it | Instead of |
| --- | --- | --- |
| Records, audit, receipts | Tables with constraints (CHECK, UNIQUE, FK) | — |
| Job queue (competition operations worker) | `SELECT … FOR UPDATE SKIP LOCKED` leases | RabbitMQ, Kafka, Redis queues |
| Idempotency | Unique keys + stored responses | Redis |
| Concurrency on a call | Row lock (`FOR UPDATE`) on `phone_calls` per event | Distributed locks |
| Metrics aggregation | SQL at scrape time | A separate metrics database |

**Why no Redis or Kafka?** Every extra system is something HUTCH must install, secure, monitor, back up and upgrade on-prem. At pilot and early production volumes (a few calls per second), PostgreSQL handles queueing, locking and idempotency well and gives transactional consistency. The outbox pattern, for example, needs the message and the change in *one* transaction, which a separate broker can't give. Redis or Kafka become worthwhile at:
- very high event rates;
- cross-service streaming;
- caching under heavy read load.

**Two database roles.**
- The Resolve app role has SELECT on the sandbox schema and limited writes on `resolve`. It cannot UPDATE receipts or audit tables.
- A separate sandbox role writes the synthetic retailer platform.

This mirrors production, where Resolve only *reads* HUTCH's systems through APIs.

## Migrations and schema

- **Alembic** migrations are forward-only and numbered (0001–0015).
- Readiness (`/readyz`) reports not-ready unless the database is at the expected head. A test checks that the expected head equals the newest migration. That bug was caught live: readiness still expected 0012.
- 0013 widens the action CHECK constraint from the registry. 0014 adds the retail tables and seed. 0015 adds usage and cost columns.
- Seed data lives in `database/seeds/`, *not* in `database/`. Postgres's init entrypoint runs every top-level file in that folder before migrations exist, which broke a fresh database during testing.

## Contracts first

- `docs/contracts.md` + `openapi.json` define the integration (now v1.4.0). Rule: change the contract first, in both repositories together.
- **Parity tests:**
  - DTO models must match OpenAPI field for field.
  - The action registry, DTO enum, database CHECK and OpenAPI enums must be identical.
  - Voice's proposal action list must equal Resolve's registry when both repos are side by side.

### The action registry

- **Before:** four action types were hard-coded in about 15 places: API `Literal`s, DTO enum, facade allow-set, worker map, sandbox targets, templates, database CHECK, OpenAPI.
- **Now:** `backend/resolve/actions.py` defines each action once: provider operation, label, source (investigation or catalogue flow), confirmation modes (`screen`, `dtmf`), feature flag, and consequence template. Everything else derives from it, and tests catch drift.
- This is how HUTCH's request for configurable rules ("this can be configurable") turns into engineering: new actions and their policies live in one place.

## Feature flags

- `RESOLVE_RETAIL_ENABLED`: the retail hotline is off by default, and the competition flows A–F are unaffected.
- `RETAIL_PROVIDER=mock|http`: sandbox or HUTCH API.
- `VOICE_LIVE_BACKEND=gemini|fake`: real model or test model.
- `RESOLVE_PACKAGE_ACTIVATION_ENABLED`: a competition-era flag that shows the pattern.

Flags are parsed strictly ("true"/"false" only). Misconfiguration fails at startup, not mid-call.

## Provider pattern (ports and adapters)

A **Protocol** declares what Resolve needs (`RetailWalletProvider`: find, get, balance, transactions, reset PIN). Each adapter implements it:
- `PostgresRetailProvider` (sandbox);
- `HttpRetailProvider`, which uses `httpx` with short timeouts and maps HTTP status to `RetailUnavailable` (retry or transfer) or `RetailRejected` (terminal).

It is the same pattern as the competition's CRM adapters (mock and HubSpot). Benefits:
- Testability.
- Switching to HUTCH's real API means changing one file.
- Business logic never sees HTTP details.

## Testing strategy

| Level | What | Count / status |
| --- | --- | --- |
| Unit | Resampler, AudioSocket codec, bridge (pacing, keypad, barge-in, gaps), breaker, meter, redaction, pricing, intent rules, registry | Voice 112, Resolve 600+ |
| Contract | DTO ↔ OpenAPI, registry ↔ DB ↔ OpenAPI ↔ Voice | In both suites |
| Integration (PostgreSQL) | Full retail scenarios through the signed API; lockouts; secrets never stored; agent view; metrics | Opt-in, run against a disposable database |
| Browser | Playwright, mock mode | 37/37 including "Phone calls" |
| End-to-end | Asterisk → worker → Resolve → PostgreSQL call | Local and full Compose stack |
| Load | 10–100 concurrent scripted calls | See chapter 8 |

**Bugs found only by end-to-end and load tests:**
- AudioSocket DTMF only works in Asterisk 20.15+ and only through the channel driver.
- The PBX sends no audio during silence, so the model's turn detection stalled.
- The call disposition was recorded too late under load, so callers who had said goodbye would have been sent to agents.
- A seed file in the init folder broke fresh databases.
- Readiness expected an old migration.
- The test model's event order differed from Gemini's, which inflated latency to 9 s until fixed.

Remember these. They show why the pilot matters.

## Questions and model answers

### Why did you rewrite the audio path instead of reusing Twilio-style code?
The old helper was never used, and it was incorrect: no anti-aliasing filter, and a non-standard μ-law. Asterisk already does G.711. We needed a stateful, low-latency resampler, which is about 80 lines with a test that proves frames join seamlessly.

### Why one process per core rather than threads?
Python's GIL limits a process to about one core for Python code. Processes also isolate failures: a crashed worker affects only its own calls.

### Is PostgreSQL a single point of failure?
In the pilot, yes (one VM). Production adds a streaming replica and backups. Calls in progress fail over to agents if Resolve can't reach the database.

### How do you deploy changes safely?
- Containers are versioned by image tag.
- The `migrate` one-shot runs before Resolve starts.
- Take a backup before each upgrade; roll back by restoring it with the previous image tags.
- Feature flags allow dark launches.
