# 1. Summary

HUTCH asked for a pilot of the Zeptaz AI agent on the **retail hotline**. Retailers call this line to check their reload wallet balance, hear their recent transactions and reset their wallet PIN. Today it is hard to get through. The pilot is **voice first** and runs **on HUTCH's own infrastructure**. Only the speech model is in the cloud.

What we propose:

| | |
| --- | --- |
| **Functions** | Wallet balance · last N wallet transactions (up to 10) · wallet PIN reset · transfer to a human agent at any time. English, Sinhala and Tamil, including mixed speech. |
| **Channel** | Phone calls on the existing hotline number, via HUTCH's SBC/SIP trunk. The chatbot for the mobile app comes in a later phase. |
| **Where it runs** | All components on HUTCH VMs. Google Gemini Live is used only for speech (audio in, audio out) over outbound HTTPS. |
| **Safety** | The AI handles language only. Identity checks, balances, transactions and the PIN reset are done by code against HUTCH's systems. PINs and codes are typed on the keypad and never reach the AI. |
| **Pilot size** | Up to 30 simultaneous calls and a defined group of retailers. 4–6 weeks of live traffic after a 2-week integration phase. |
| **Servers (pilot)** | One 8 vCPU / 16 GB VM, or three small VMs (section 6). Sized from our load tests. |

Everything in this document has been built and tested end to end in our lab against synthetic data:
- an Asterisk PBX passing calls and keypad digits to our telephony workers;
- the retailer identity check, balance, transactions and PIN reset;
- the agent dashboard and a load test of 100 simultaneous calls.

Two things remain to be done with HUTCH: connecting to HUTCH's real systems, and testing with real Gemini speech on phone audio. That is the purpose of the pilot.

# 2. How a call works

![On-premises architecture](figures/fig_topology.png)

1. A retailer calls the hotline. HUTCH's SBC delivers the call to our **Asterisk PBX** over SIP.
2. Asterisk hands the call audio and keypad digits to a **telephony worker** through AudioSocket, Asterisk's built-in audio streaming interface.
3. The worker streams the caller's speech to **Gemini Live**, which understands it and speaks the replies. Gemini is not allowed to decide anything. Every caller request goes to **Resolve**, our decision engine.
4. Resolve verifies the retailer and reads the balance or transactions from **HUTCH's retailer platform**. For a PIN reset, it asks the platform to issue a new PIN by SMS. Every answer Resolve returns comes from HUTCH's data.
5. When the caller asks for a person, presses 0, fails verification, or the AI path is unavailable, Asterisk puts the call in the **existing agent queue**. No call ends in silence.

![Balance call](figures/fig_seq_balance.png)

### Identity: step-up verification

![Identity states](figures/fig_identity_states.png)

| To do this | The caller must |
| --- | --- |
| Hear balance or transactions | Call from the retailer's **registered number** *and* type their **retailer ID** on the keypad |
| Reset the wallet PIN | Additionally type a **6-digit code sent by SMS** to the registered number, then **press 1** to confirm |

Why step-up:
- A caller number alone can be faked, but someone faking it never receives the SMS code.
- The new PIN goes only to the registered number by SMS, so even a successful impostor never hears it.

Failed attempts get one uniform answer, so the line cannot be used to discover which IDs exist. Repeated failures lock the call and transfer it to an agent:
- 3 failures on one call;
- 5 failures for one ID in 30 minutes;
- 10 failures from one number in 60 minutes.

![PIN reset](figures/fig_seq_pin.png)

# 3. Functions in the pilot

| Function | Caller says (any language) | System does | Result |
| --- | --- | --- | --- |
| Wallet balance | "What's my balance?", "මගේ ශේෂය කීයද", "என் இருப்பு எவ்வளவு" | Reads the wallet from the retailer platform | Amount and time of the balance |
| Recent transactions | "Last five transactions" | Reads the latest N entries (default 3, maximum 10) | Date, type, amount, masked counterparty for each |
| PIN reset | "I forgot my PIN" | SMS code, then confirmation by keypad 1, then the platform issues the PIN | New PIN by SMS to the registered number, plus a receipt number |
| Agent | "Agent", "a person", or pressing 0 | Transfers to `retail_agents` | Caller queued for a human |
| Unclear request | Anything else | Explains what it can do; after two misses, offers an agent | No guessing |

**Each completed PIN reset produces a receipt.** It records what was offered, when the caller confirmed and how (keypad), the platform's reference and the masked delivery number. The receipt is sealed with a SHA-256 digest so it cannot be altered unnoticed. Supervisors see every call on the agent dashboard: masked caller number, verification step reached, what was asked, the outcome and the model cost. Transcripts and typed digits are not stored.

# 4. Integration points

| # | Integration | Direction | What we need from HUTCH | Status |
| --- | --- | --- | --- | --- |
| 1 | SIP trunk from SBC to Asterisk | HUTCH → us | SBC address, codecs (G.711 A-law), DTMF RFC 4733, the hotline number, RTP port range, NAT details | PBX configured with an SBC template; tested with softphones |
| 2 | Retailer platform API | us → HUTCH | Find retailer by ID, read wallet, read transactions, request a PIN reset (with idempotency key) | Adapter built to a proposed REST contract; maps to the real API once shared |
| 3 | SMS gateway | us → HUTCH | Send a one-time code to a registered number (HTTP or SMPP) | Built against a test outbox |
| 4 | Agent queue | us → HUTCH | Where transferred calls go: queue extension or SIP URI of the call centre ACD | `retail_agents` queue in place |
| 5 | Gemini API | us → Google | Outbound HTTPS 443 from the worker VM; a HUTCH-owned Google Cloud project and key | In use |
| 6 | Monitoring | HUTCH → us | Prometheus scrape (or export to HUTCH's monitoring) | `/metrics` on Resolve and workers |
| 7 | CRM (later phase) | us → HUTCH | CRM product and API for case notes | Pattern exists (HubSpot adapter); phase 2 |

The **integration checklist** (separate document) lists the exact questions for the engineering meeting.

# 5. What runs on-prem and what runs in the cloud

| Component | Where | Why |
| --- | --- | --- |
| Asterisk PBX | On-prem | SIP must terminate inside HUTCH's network, next to the SBC |
| Telephony workers | On-prem | Audio and keypad digits stay inside; only speech audio goes to Gemini |
| Resolve (decisions, identity, actions) | On-prem | Retailer data, verification and actions never leave HUTCH |
| PostgreSQL | On-prem | Call records, receipts, audit |
| Agent dashboard | On-prem | Internal staff only |
| **Gemini Live** | Google cloud | Natural Sinhala and Tamil speech recognition and speech output; no comparable local model today |

**What goes to Google:** the caller's voice audio during the call, and Resolve's reply text, which Gemini speaks. Retailer IDs, codes, PINs and keypad entries are never sent; while the caller types, the model receives silence.

**What HUTCH should approve:** a data processing agreement covering Gemini. Sri Lanka's Personal Data Protection Act (No. 9 of 2022, amended in 2025) has its key provisions in force from 1 January 2027. A production rollout will be under it.

# 6. Servers and specifications

These figures come from our load tests (section 7). The system itself uses little CPU because no AI model runs locally.

### Pilot (up to 30 simultaneous calls)

| Option | VM | vCPU | RAM | Disk | Runs |
| --- | --- | --- | --- | --- | --- |
| A (simplest) | 1 VM | 8 | 16 GB | 100 GB SSD | Everything, via Docker Compose |
| B (separated) | PBX | 2 | 4 GB | 20 GB | Asterisk |
| | Voice | 4 | 8 GB | 20 GB | 3 telephony workers |
| | App + DB | 4 | 16 GB | 200 GB SSD | Resolve, dashboard, PostgreSQL |

Operating system: Ubuntu 24.04 LTS with Docker Engine 27+ and NTP time sync. No GPUs.

### Production estimate (about 100 simultaneous calls; confirmed after the pilot)

| VM | Count | vCPU | RAM | Notes |
| --- | --- | --- | --- | --- |
| PBX | 2 (active/standby) | 4 | 8 GB | Asterisk 22 LTS |
| Voice | 2 | 4 | 8 GB | 4 workers each; either VM can carry the full load (N+1) |
| App | 2 | 4 | 8 GB | Resolve and dashboard behind HUTCH's load balancer |
| DB | 1 + replica | 8 | 32 GB | 500 GB SSD, daily backups |

### Network

- **Inbound:** SIP 5060/udp and RTP 10000–10099/udp, from the SBC only.
- **Dashboard:** 8081/tcp, behind HUTCH's TLS proxy.
- **Outbound:** HTTPS 443 to Google's Gemini endpoint only.

# 7. What we have measured

- **End-to-end calls in our lab.** An Asterisk PBX received a call, and the keypad retailer ID reached our worker as RFC 4733 DTMF. The retailer was verified, and balance, transactions and goodbye were answered from the database. The call ended correctly. This was done twice: on a developer machine, and with the complete on-prem Docker stack built from scratch.
- **Load.** We ran 10, 25, 50 and 100 simultaneous scripted phone calls. These used a simulated speech model, so we measure our own system without paying for model calls.

| Simultaneous calls | Workers | Completed | Reply latency p95* | Worker CPU (mean / p95) |
| --- | --- | --- | --- | --- |
| 10 | 1 | 10/10 | 2.0 s | 35% / 55% of a core |
| 25 | 1 | 25/25 | 2.0 s | 47% / 69% |
| 50 | 2 | 50/50 | 2.0 s | 38% / 62% each |
| 100 | 2 | 99/100 | 2.5 s | 60% / 94% each |

\* From the moment the caller stops talking to the first sound of the reply. This includes 0.7 s for the model to decide the caller has finished and about 0.7 s for the model to start speaking. Our own processing (Resolve, database, audio) takes under 0.2 s.

**Planning figure:** about **30 simultaneous calls per worker CPU core**. Resolve and PostgreSQL stayed under 8% of a core even at 100 calls.

![Latency budget](figures/fig_latency_budget.png)

# 8. Cost per call

The cost that grows with each call is the Gemini model. Infrastructure is HUTCH's.

| Rate (Google list price, preview model, checked November 2026) | USD per 1M tokens |
| --- | --- |
| Audio in (Google bills ~25 tokens per second of audio) | 3.00 |
| Audio out | 12.00 |
| Text in / text out | 0.75 / 4.50 |

In October we measured a 3-turn browser call at **USD 0.055**. That's about **LKR 16.5** at 300 LKR/USD. Planned optimisations bring it to about **USD 0.013 (LKR 4)**:
- speak once per turn;
- keep replies short;
- send only the reply text;
- keep a short memory;
- use caching.

The figure quoted in our first meeting (LKR 5–6 of API cost) assumes those optimisations are in place.

![Cost](figures/fig_cost.png)

During the pilot, every call's actual token usage is recorded and priced, both on the dashboard and in the metrics. **The pilot produces the real cost per call**, on real retail calls in Sinhala, Tamil and English. Production pricing should be set from that number.

Suggested commercial structure:
- **Pilot:** fixed integration and support fee, with model usage passed through at cost.
- **Production:** a per-call fee (or per resolved call), agreed after the pilot from measured costs, with HUTCH providing the infrastructure.

# 9. Phases

| Phase | Duration | Scope | Exit criteria |
| --- | --- | --- | --- |
| 0. Integration | ~2 weeks | Deploy on HUTCH VMs, SIP trunk test, retailer API and SMS adapters on HUTCH test environments, Gemini project and quota, data processing agreement | Test calls pass end to end on HUTCH infrastructure |
| 1. Pilot | 4–6 weeks | Voice, three functions, a defined retailer group, capped at 30 channels, every call visible on the dashboard | KPIs below are met; no security incidents |
| 2. Extend | After review | More intents (e.g. failed reload, commission queries), the chatbot in the retailer app, CRM case notes, optimised cost profile | Agreed with HUTCH |
| 3. Production | After review | Full traffic, high-availability VMs, Asterisk 22 LTS, monitoring integration | Production SLA |

### Pilot success measures (proposed)

| Measure | Target |
| --- | --- |
| Calls completed without an agent (containment) | ≥ 60% of identified callers |
| Correct understanding of the request (sample review, SI/TA/EN) | ≥ 90% |
| Reply latency, p95 | ≤ 2.5 s |
| Wrong balance, wrong transaction or PIN disclosed | 0 |
| Measured model cost per call | Reported weekly |
| Caller satisfaction (press 1–5 at the end, optional) | Reported weekly |

# 10. Risks and how we handle them

| Risk | Mitigation |
| --- | --- |
| Gemini Live is a preview model, with no availability SLA | Circuit breaker: during an outage, calls go straight to agents. Model ID is configurable. |
| Sinhala/Tamil recognition on 8 kHz phone audio is untested at scale | Measured in Phase 0 on recorded test calls. Recognition hints for retail terms. Identity and PIN entry use the keypad, not speech. |
| Gemini concurrent-session quota | Confirm and raise the quota on HUTCH's Google project before Phase 1 |
| Personal data in the cloud | Only audio and reply text. Keypad data silenced. Data processing agreement. Logs mask numbers. |
| Retailer API differs from our proposed contract | One adapter file to change. Sandbox keeps testing independent. |
| Asterisk 20 enters security-only support (Oct 2026) | Pilot on 20.15; production on Asterisk 22 LTS (supported to Oct 2028) |

# 11. Next steps

1. Engineering session with HUTCH's team (Bhathiya, Ruwan) to walk through the checklist.
2. HUTCH provides the test environment: VMs, SBC trunk, retailer API and SMS test access.
3. Phase 0 deployment and the first live test calls on HUTCH infrastructure.
4. Pilot go-live with an agreed retailer group.
