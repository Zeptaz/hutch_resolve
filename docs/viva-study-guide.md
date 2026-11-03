# HUTCH Resolve: viva study guide

## 30-second explanation

HUTCH Resolve is a **synthetic telecom complaint resolution prototype**. A customer describes a balance, recharge, data, connectivity, or VAS problem in English, Sinhala, or Tamil through chat or voice. Gemini interprets the language; deterministic Python code reads account evidence, reconciles it, and decides what can safely happen next. The customer sees the source records and calculation, explicitly confirms any offered action, and gets a hashed Trust Receipt after the operation reaches a terminal result. Unexplained or conflicting cases go to an agent with the evidence attached. **No real HUTCH account or API is connected.**

## Architecture to draw on a board

`React/TypeScript browser (customer /chat, agent /agent)` → `/api/v1` → `one FastAPI Resolve process` → `PostgreSQL 18`.

Inside Resolve: API/auth → conversation controller → typed in-process Resolve facade → sandbox provider/reconciliation → proposal/confirmation → leased operation worker → receipt and agent queue. The controller calls Gemini for extraction, optional wording, and knowledge-card answers. The optional **separate Zeptaz Voice service** streams browser audio over WebSocket, uses Gemini Live, and sends signed final transcripts to the same Resolve conversation service. There is no broker, Redis, or separate chatbot backend. The browser polls operation status.

PostgreSQL has two logical areas: `sandbox` contains **synthetic** telecom source data (charging ledger, recharge, quota, VAS, incidents, CRM); `resolve` contains sessions, conversations, cases, immutable investigation revisions, proposals, confirmations, operations, receipts, and audit events. A separate provider write credential changes sandbox state. In production, adapters would need to be replaced with authorized HUTCH integrations.

## One customer journey: the facts and state transitions

1. **Identify scope.** Demo login maps to a configured synthetic account and fixture run. The session, never the prompt or phone number, determines what records can be read.
2. **Understand the request.** A Gemini JSON-schema extraction proposes intent, complaint type, language, dates, and reported facts. Code validates and asks for missing details. Structured buttons work if the model is unavailable.
3. **Investigate.** The facade creates a case and an immutable investigation revision. Provider adapters fetch source records; Python checks sequence, completeness, freshness, currency, reversals, duplicates, and totals. Evidence is `SUFFICIENT`, `PARTIAL`, or `CONFLICTING`.
4. **Explain or escalate.** The balance outcome is `EXPLAINED`, `PARTIALLY_EXPLAINED`, `UNEXPLAINED`, or `INSUFFICIENT_EVIDENCE`. A conflict or missing money is not described as resolved. The explanation links to evidence IDs; a review ticket can be offered.
5. **Offer an action.** Code allows `DEACTIVATE_VAS`, `SEND_SETTINGS_INSTRUCTIONS`, or `CREATE_REVIEW_TICKET` only when eligible. Package activation exists behind a disabled-by-default feature flag. The offer binds target, case, investigation, and proposal hash, and expires after five minutes.
6. **Confirm and execute.** The customer must use the explicit decision control; typed or spoken “yes” is not sufficient. Acceptance records a confirmation and a `PENDING` operation. A leased worker performs the idempotent provider write and records `SUCCEEDED`, `FAILED`, or a review-required/uncertain outcome. `PENDING` is never presented as success.
7. **Prove the result.** A terminal operation produces an append-only Trust Receipt with investigation findings, evidence references, action, status, and SHA-256 digest. The agent dashboard can inspect the case and record internal review history.

## Reconciliation: the viva calculation

All money uses **integer LKR minor units** to avoid floating-point rounding. The simple case A example is `LKR 1,000 − 499 package − 60 VAS − 21 usage = LKR 420`. In code, the general balance is **opening balance + ledger credits − ledger debits = expected closing balance**, compared with the recorded closing snapshot and the customer's claim. Itemised calls, SMS, and data explain a posting only when their charges sum exactly to it; otherwise the posting remains the source of truth and the itemisation is marked incomplete. The result separates the amount explained by records from any unexplained amount. Duplicate charges, a captured but uncredited recharge, an invalid reversal, and VAS charges without activation evidence are flagged. Missing snapshots or sequence gaps produce insufficient evidence; the system does not invent a number.

Data depletion is a **separate byte-based quota reconciliation**; connectivity checks use package/service/incident evidence and freshness. Do not mix data bytes with monetary postings. A failed recharge with no captured payment is reported as a failed attempt, not lost money. A refunded VAS charge is not counted as an outstanding charge.

## Where AI stops

Gemini handles intent/language extraction, optional chat reply rewriting, and how-to answers from at most three reviewed knowledge cards. Model output is JSON-schema constrained at temperature zero, validated by code, and bounded by turn deadlines. Critical values, eligibility, arithmetic, authorization, action execution, and receipt contents come from code and persisted records. If extraction fails or the provider hits a timeout/quota limit, the app offers structured choices. If an answer introduces unsupported numbers, contacts, or domains, it falls back to card text. Sinhala/Tamil and romanized replies are machine generated or draft UI strings and have **not** had full fluent-speaker review. Avoid claiming that a language model can prove a financial conclusion.

## Reliability and security answers

| Likely question | Short answer |
| --- | --- |
| What prevents another customer's data appearing? | Opaque hashed session credentials bind a customer to an account and fixture run. Every case and nested evidence/operation read is scoped again in the API/facade. Agents are run scoped. |
| What stops a forged browser action? | HttpOnly, SameSite cookies; Secure cookies on HTTPS; exact Origin and CSRF checks on mutations; role checks; server-generated trusted context. |
| What if a request is repeated? | Stable client turn IDs and scoped idempotency keys store a request fingerprint/result. An identical retry replays; a changed body conflicts. Provider writes use stable operation keys. |
| What if the worker crashes? | Operations are durable and leased. Expired/uncertain work is recovered with the same provider key; the UI only claims success after a terminal provider result. |
| What if two turns race? | One persisted turn claim per conversation and expected versions serialize them. Stalled turns need safe recovery; an agent can auditably reconcile one only after related operations are settled. |
| Can the model authorize an action? | No. The allowlist, eligibility, proposal hash/expiry, session scope, and explicit decision are all enforced by Resolve code. |
| How is Voice trusted? | Resolve provisions a short-lived, origin-bound, single-use browser grant. Voice callbacks use HMAC-SHA256 over timestamp, event ID, and exact body digest; Resolve checks time, signature, binding, account/session/conversation scope, and replay IDs. Final transcripts enter the same conversation engine as text. |
| What does the receipt hash prove? | It detects a changed receipt body. It is **not** a digital signature or proof that a third-party billing system is correct. The evidence references and provider result support the actual conclusion. |

## Demo and honest limits

**Good two-case demo:** A shows a reconciled balance, a VAS stop offer, explicit confirmation, pending-to-terminal operation, and receipt. D shows a balance conflict (recorded LKR 350 versus expected LKR 420), no unsupported account change, and human review in `/agent`. Explain the *state transitions*, not just the screens.

This is a prototype using seeded synthetic records and demo identity, with no OTP or real HUTCH integration. HubSpot is optional; the hosted demo defaults to mock CRM. Package activation is off by default. Voice has signed service-path and synthetic-audio checks, but physical microphone/speaker behavior, repeated live interruptions, and native-language quality still need qualification. A model or network outage may degrade free-text chat to structured controls. The implementation targets one Resolve worker and one Voice worker; multi-worker soak is open. Do not claim production readiness or real-account correctness.

## Five questions to rehearse aloud

1. **Why use AI at all?** To map varied English/Sinhala/Tamil customer language into structured intent and make grounded replies readable; deterministic rules handle financial truth and actions.
2. **How does a customer know why money disappeared?** Show opening/closing snapshots, sequenced signed ledger entries, itemised usage where complete, the exact equation, evidence IDs, and any unexplained gap.
3. **What happens when sources disagree?** Mark evidence `CONFLICTING`, avoid asserting a cause or completing an unsafe change, and offer an evidence-backed agent review.
4. **How do you avoid duplicate VAS stops or tickets?** Persist confirmation and operation first, use scoped idempotency plus a stable provider operation key, and recover an uncertain worker result without changing the request identity.
5. **What would production integration require?** Replace synthetic adapters with authenticated, least-privilege HUTCH data/action APIs; add real identity verification, data governance, provider contracts, load/soak tests, and human language review.

**Code anchors:** `backend/resolve/app/main.py` (wiring), `conversation/service.py` and `extraction.py` (dialogue), `providers/sandbox.py` and `services/reconstruction.py` (evidence/math), `services/facade.py` (case/proposal/confirmation), `services/operations.py` (worker/receipt), `app/auth.py` and `app/voice_api.py` (security/Voice), `docs/contracts.md` and `docs/contracts/openapi.json` (API).
