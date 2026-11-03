# The competition engine (still inside the system)

HUTCH saw the competition demo, so expect questions about it. It still runs, behind the same Resolve service, and future phases will reuse it.

## The problem it solved

Prepaid customers see their balance change but not why. A typical complaint: *"I reloaded Rs. 1,000 this morning. Why is my balance only Rs. 420?"* Answering it means rebuilding several events in order:
- a recharge;
- a package renewal;
- a VAS charge;
- billable usage.

## How it works

1. **Understand:** Gemini text extraction (prompt `extract-v8`) turns a message in English, Sinhala or Tamil (including Singlish and Tanglish) into a structured complaint: type, time window, reported amounts.
2. **Investigate** with deterministic code: read ledger postings, snapshots, usage and subscriptions, and **reconcile in integer cents**. For example: 1,000 − 499 − 60 − 21 = 420.
3. **Classify the outcome:** EXPLAINED, PARTIALLY_EXPLAINED, UNEXPLAINED or INSUFFICIENT_EVIDENCE, with the explained and unexplained amounts. Nothing is estimated.
4. **Evidence state:** SUFFICIENT, PARTIAL or CONFLICTING, decided by rules. CONFLICTING blocks account changes.
5. **Offer an allow-listed action.** The options are:
   - stop a VAS renewal;
   - send settings instructions;
   - create a human review ticket;
   - activate a package (behind a flag).

   Each offer is a proposal with a SHA-256 hash that expires after 5 minutes.
6. **Explicit consent:** an on-screen button bound to that proposal.
7. **Execute** through a leased worker: PENDING → SUCCEEDED / FAILED / UNKNOWN (retried up to 3 times, then REVIEW_REQUIRED). Idempotent per operation.
8. **Trust Receipt:** append-only, with a SHA-256 digest.

Six seeded cases (A–F) and eleven synthetic lines covered:
- a balance or recharge deduction;
- data depletion;
- no internet despite an active package;
- a balance conflict;
- a payment captured but not credited;
- a VAS charge with no activation record.

## What the pilot reused and what it added

| Reused | Added for the pilot |
| --- | --- |
| Resolve service, PostgreSQL, migrations, contracts | Retail phone bounded context (its own tables) |
| Allow-listed actions, proposal hash, expiry, receipts | Action registry; keypad confirmation |
| Voice service with Gemini Live, grounded speech, one tool | Phone transport (AudioSocket), resampling, pacing, keypad, gap filling |
| HMAC-signed Voice ↔ Resolve calls, idempotent events | Telephony session and keypad endpoints |
| Agent dashboard | "Phone calls" view |
| Provider pattern (sandbox, HubSpot CRM) | Retail sandbox + HTTP adapter; SMS outbox |

## Why retail phone calls got their own tables

Competition sessions, voice bindings and cases have foreign keys to **prepaid subscriber accounts**. Retailers are a different kind of party: a wallet, a retailer ID and a registered number. Forcing retailers into subscriber tables would have broken those constraints, or meant weakening them.

So the hotline has a separate **bounded context** (a domain-driven design term): `phone_calls`, `phone_events`, `retail_actions` and `retail_identity_failures`. It reuses the same *patterns*, and the same action registry and constraints.

## Questions and model answers

### Is the competition demo still working?
Yes. Flows A–F are unchanged and the full Resolve suite passes. The retail hotline is behind `RESOLVE_RETAIL_ENABLED`.

### Could the hotline answer "why did my balance drop" for retailers?
That's the reconciliation engine's strength. A Phase 2 intent could reconcile wallet transactions against reported reload sales and commissions, the same way it reconciled prepaid balances.

### Why integer cents?
Floating-point binary can't represent 0.10 exactly, so sums drift. Money is always stored and computed as integer minor units (LKR cents) and formatted only for display.
