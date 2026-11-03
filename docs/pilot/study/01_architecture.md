# Final architecture

![Topology](figures/fig_topology.png)

## Components

| Component | Technology | Responsibility | Holds state? |
| --- | --- | --- | --- |
| HUTCH SBC | HUTCH's existing Session Border Controller | Delivers hotline calls over SIP; protects HUTCH's core network | — |
| PBX | Asterisk 20.15 LTS (pilot) / 22 LTS (production), PJSIP | Ends the SIP call, decodes G.711, runs the dialplan, queues to agents | Call channels only |
| Telephony worker ×N | Python 3.12 asyncio + FastAPI control API | AudioSocket server, audio bridge, keypad capture, Gemini Live session, call registry, metrics | In memory, per call |
| Speech model | Google Gemini Live (`gemini-3.1-flash-live-preview`) | Speech recognition, deciding when the caller has finished, speaking replies | Its own session context |
| Resolve | Python 3.12, FastAPI, SQLAlchemy | Identity, intent, retail reads, PIN reset lifecycle, receipts, agent API, metrics | PostgreSQL |
| Database | PostgreSQL 18 | Phone calls, events, actions, receipts, identity failures; sandbox retailer data | Yes |
| Agent dashboard | React 19 + Vite, served by nginx | Live and past calls, timelines, receipts; existing case review | — |
| Retailer platform | HUTCH system (sandbox in tests) | Retailer lookup, wallet, transactions, PIN issue + SMS | HUTCH |
| Monitoring | Prometheus (optional profile) | Scrapes `telephony_*` and `hotline_*` metrics | Time series |

## One call, step by step

1. **SIP setup.** The SBC sends `INVITE` for the hotline number to Asterisk. Asterisk answers and runs the `retail-hotline` dialplan.
2. **Worker choice and registration.** The dialplan picks a worker at random from `VOICE_WORKERS`. It calls `POST http://worker:8091/calls` with the caller and dialed numbers, and the worker returns a fresh call UUID as plain text. If that fails, the caller number is withheld, or the response isn't a UUID, the dialplan goes straight to the agent queue.
3. **Media bridge.** `Dial(AudioSocket/worker:9092/<uuid>)` opens a TCP connection and sends the UUID. From then on, Asterisk sends 20 ms frames of 8 kHz 16-bit audio, plus keypad digits as DTMF frames, which the AudioSocket channel forwards from Asterisk 20.15. The worker sends audio back.
4. **Resolve session.** The worker calls Resolve `POST /integrations/telephony/sessions`, signed with HMAC. Resolve creates a `phone_calls` row with state `AWAITING_ID` and returns the opening reply, which carries a keypad request for the retailer ID.
5. **Speech session.** The worker opens a Gemini Live WebSocket session. It configures phone rules, retail vocabulary, server-side voice activity detection and a single tool, `forward_final_turn_to_hutch_resolve`. Then it asks Gemini to speak the opening.
6. **Keypad identity.** The caller types the ID and `#`. While they type, the worker sends silence to Gemini, then posts the digits to Resolve `/integrations/telephony/keypad`. Resolve checks three things:
   - the ID exists;
   - the caller number matches the registered number (compared as keyed hashes);
   - the ID is not locked.

   If all pass, it moves the call to `VERIFIED_CALLER`, answers any question the caller asked earlier, and returns the reply.
7. **Spoken turns.** Gemini transcribes the caller and decides they have finished after 0.7 s of silence. It calls the tool, and the worker sends the transcript to Resolve `/integrations/voice/turns`. Resolve classifies the request (keyword rules, then the Gemini fallback), reads the provider, and returns the exact text. The worker gives that text back to Gemini as a "session memory snapshot", and Gemini speaks it. Audio is converted to 8 kHz and paced into Asterisk.
8. **End.** A goodbye makes Resolve set `end_session`, so the worker plays the last reply and hangs up the AudioSocket. A request for an agent (or a lockout) makes Resolve set `transfer_to: retail_agents`. The worker records the disposition, and the dialplan reads it (`GET /calls/{id}/disposition`) and runs `Queue(retail_agents)`.
9. **Accounting.** The worker sends lifecycle events (`connected`, `usage` with token counts, `disconnected`). Resolve prices the usage and stores it on the call.

## Trust boundaries

| Boundary | Protection |
| --- | --- |
| SBC → Asterisk | Identify the trunk by source IP only. Firewall SIP/RTP to the SBC. Softphones need username/password. |
| Asterisk → worker control API | Private network; IP allowlist (`TELEPHONY_CONTROL_ALLOWED_IPS`); non-IP clients refused |
| Worker ↔ Resolve | HMAC-SHA256 over timestamp, event ID and body digest; ±60 s clock window; event IDs are idempotent and replays must match exactly |
| Worker → Gemini | TLS to Google with an API key, outbound only. Only audio and reply text are sent; keypad entry is silenced. |
| Resolve → retailer platform | Bearer token (or mTLS) over HTTPS; idempotency key on PIN reset |
| Dashboard users → Resolve | Agent session cookie + CSRF on changes; nginx proxy; metrics path blocked at nginx |
| Model output → caller | The model only speaks Resolve's text. Its own speech is dropped unless it is tied to a Resolve result. It cannot confirm actions. |

## What is stored, and what is not

| Stored (Resolve database) | Not stored anywhere |
| --- | --- |
| Masked caller number (`*******0039`) + keyed hash for matching | Full caller number in call records or logs |
| Identity state, attempt counts | Retailer IDs, one-time codes or PINs typed (only the digit count is kept) |
| Intent per turn and how it was classified | Transcripts (the Voice service keeps them in memory only) |
| Retail action: offer text, proposal hash, status, receipt + digest | The new PIN (only the platform knows it; the sandbox stores a scrypt hash) |
| Token usage, duration, LKR cost, price version | Audio |

## The contracts between services

- **Voice ↔ Resolve contract v1.4.0.** It is in `docs/contracts.md` and `docs/contracts/openapi.json`. Phone calls add two optional reply fields:
  - `keypad`: purpose (`retailer_id`, `otp` or `decision`), number of digits, timeout, and for decisions the proposal ID and hash;
  - `transfer_to`: the agent queue to hand the call to.
- **Two new signed endpoints:** `/integrations/telephony/sessions` and `/integrations/telephony/keypad`.
- **Action registry.** One Python list defines each action: its provider operation, labels, allowed confirmation modes and feature flag. Tests fail if the database CHECK constraint, the OpenAPI enums or the Voice contract disagree with it.

## Questions and model answers

### Why is Resolve separate from the Voice service?
Separation of concerns, plus a security boundary. Voice deals with audio, timing and the model; it is stateless per call and scales by adding workers. Resolve owns identity, data access and actions, and it is the only component that talks to HUTCH systems. If Voice or the model misbehaves, it still cannot change an account. It can only forward a transcript or keypad digits, and Resolve decides what happens.

### Why does the model speak Resolve's text instead of answering itself?
Because language models can state wrong numbers fluently. Resolve produces the exact reply from HUTCH data. The model only turns it into speech in the caller's language. Model audio that isn't tied to a Resolve result is dropped by the worker.

### What happens if Resolve is down?
The worker cannot open a session. The dialplan sees no valid disposition and queues the caller to agents. Mid-call failures produce a `fallback` disposition and the same transfer.

### Where would a CRM fit?
Resolve already has a provider pattern for the CRM (a HubSpot adapter, used for review tickets in the competition system). For the hotline, a phase-2 adapter would write a case note for each transferred call, so the agent sees what the caller already did.
