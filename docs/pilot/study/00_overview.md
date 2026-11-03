# How to use this guide

This guide explains the **improved system**: the retail hotline pilot built after the competition. It also covers the knowledge you need to defend every choice in it. Each chapter ends with likely questions and model answers. The "Question bank" chapter near the end holds more than 100 questions, grouped by who is likely to ask them.

Three rules for answering in a meeting:

1. **Say what is measured, what is designed, and what is assumed, and keep them apart.** For example: "We measured p95 2.0 s at 50 calls with a simulated model. Real Gemini latency on phone audio is what the pilot measures." Precision wins trust. Overclaiming loses it.
2. **Answer "why X and not Y" with a trade-off, not a preference.** Every choice here has a better alternative under some conditions. Know what those conditions are and why they don't apply to this pilot.
3. **If you don't know, say what you would check and how.** "I'd confirm that against the Asterisk version table" is a good answer. A guess is a bad one.

## The 30-second explanation

> Retailers call the HUTCH hotline for three things: their wallet balance, their recent transactions and a PIN reset. Our AI agent answers the phone in Sinhala, Tamil or English, verifies the retailer by caller number and a retailer ID typed on the keypad, and reads the answer from HUTCH's own systems. For a PIN reset it sends an SMS code, asks the caller to press 1, and HUTCH's platform texts the new PIN to the registered number. The AI only handles language: every number and every action comes from code and HUTCH's data. It all runs inside HUTCH's data centre; only the speech model is in Google's cloud, and if it fails, callers go straight to a human agent.

## The 2-minute explanation

Add these points to the 30-second version:

- **Phone path.** HUTCH's SBC sends the call over SIP to an **Asterisk** PBX. Asterisk bridges the call to our **telephony worker** using **AudioSocket**, Asterisk's simple TCP audio interface. The worker converts the 8 kHz phone audio to 16 kHz for **Gemini Live**, and converts Gemini's 24 kHz speech back to 8 kHz. It sends the audio back in steady 20 ms frames.
- **Decisions.** Every time the caller finishes speaking, Gemini calls one tool, which sends the transcript to **Resolve**. Resolve classifies the request with multilingual rules (Gemini is a fallback), checks identity, and calls the retailer platform. It returns the exact reply text, which Gemini then speaks.
- **Security.** Identity is step-up:
  - Registered number plus retailer ID unlocks balance and transactions.
  - An SMS one-time code unlocks the PIN reset.
  - Keypad digits never go to the AI; while the caller types, the model hears silence.
  - The PIN reset is a hash-bound offer that expires after 5 minutes. Only keypad 1 can confirm it.
  - Each reset produces a SHA-256-sealed receipt.
- **Scale.** We load-tested 100 simultaneous calls on two worker processes: 99 of 100 completed, with p95 reply latency 2.5 s. The planning figure is about 30 calls per CPU core. Resolve and the database barely register.
- **Cost.** The variable cost is Gemini tokens. Every call's usage is metered and priced in LKR, so the pilot gives HUTCH the real cost per call.

## What changed since the competition

| Area | Competition system | Pilot system |
| --- | --- | --- |
| Use case | Prepaid customer complaints A–F (balance reconciliation, VAS, data) | **Retail hotline**: wallet balance, transactions, PIN reset (A–F still there, behind a flag) |
| Channel | Browser chat and a browser voice call (WebSocket) | **Real phone calls**: SIP → Asterisk → AudioSocket, plus the browser |
| Identity | Demo login in the browser | **Caller number + keypad retailer ID + SMS code** |
| Confirmation | On-screen buttons | **Keypad 1/2** on phone; buttons in the browser |
| Hosting | Railway + Vercel | **On-prem Docker Compose** on HUTCH VMs; only Gemini in the cloud |
| Scale | One process, SQLite grant store | **N telephony workers**, load-tested to 100 concurrent calls |
| Cost | Estimated from one measured call | **Every call metered and priced** (tokens × price table × LKR rate) |
| Operations | Logs | **Prometheus metrics**, PII-masked logs, agent "Phone calls" view, circuit breaker |
| Actions | Four action types hard-coded in about 15 places | **One action registry**, with tests that keep the API, database and contract in step |

## Where things live

| Repository | Folder | What |
| --- | --- | --- |
| `hutch_resolve` | `backend/resolve/services/retail_phone.py` | The hotline conversation: identity, intents, PIN reset, receipts |
| | `backend/resolve/services/retail_intents.py` | Multilingual intent rules + Gemini fallback |
| | `backend/resolve/providers/retail.py`, `retail_http.py` | Retailer platform: sandbox and HTTP adapter |
| | `backend/resolve/actions.py` | Action registry |
| | `backend/resolve/app/telephony_api.py`, `phone_api.py` | Signed telephony endpoints, agent view, metrics |
| | `deploy/onprem/`, `docs/onprem/INSTALL.md` | On-prem stack and install guide |
| `hutch_zeptazvoice` | `telephony/` | AudioSocket codec, bridge, worker, metrics |
| | `core/audio/resample.py` | Streaming FIR resampler |
| | `core/services/fake_live.py`, `breaker.py`, `usage.py` | Test model, circuit breaker, token meter |
| | `deploy/asterisk/` | PBX image and dialplan |
| | `loadtest/` | Scripted callers, load stages, reports |

## Verification status (be precise about this)

| Verified | How |
| --- | --- |
| Asterisk → AudioSocket → worker → Resolve → PostgreSQL call with keypad identity and three spoken turns | Local machine and full on-prem Compose stack, with simulated model |
| Retail logic: identity, lockouts, OTP, PIN reset, receipts, no secrets stored | Automated end-to-end tests on real PostgreSQL |
| 100 concurrent calls | Load test with simulated model |
| Agent dashboard "Phone calls" | Browser tests (mock) and API tests (PostgreSQL) |

| **Not yet verified** | **Plan** |
| --- | --- |
| Real Gemini Live on 8 kHz phone audio in Sinhala/Tamil | Phase 0 test calls with recorded speech |
| Real SBC trunk and real phones | Phase 0 with HUTCH |
| HUTCH retailer API and SMS gateway | Adapters built to a proposed contract; map when shared |
| Gemini concurrent-session quota | Confirm on HUTCH's Google project |
