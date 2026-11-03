# Question bank

Short model answers, grouped by who usually asks. Longer explanations are in the chapters indicated.

## A. Senior stakeholder / business

**A1. What exactly will the pilot do?**
It answers HUTCH's retail hotline calls. Retailers can check their wallet balance, hear recent transactions and reset their PIN, in Sinhala, Tamil or English, with an agent available at any time. It runs on HUTCH's servers.

**A2. Why should we trust an AI with retailer accounts?**
The AI only listens and speaks. Identity, data and changes are handled by code against HUTCH's systems. PINs and codes are typed on the keypad and never reach the AI. Account changes need keypad confirmation and produce a sealed receipt. (Ch. 4)

**A3. What happens if it doesn't understand someone?**
It explains what it can do. After two misses, or whenever the caller asks, it transfers to an agent. Nobody is left in a loop.

**A4. What if the AI service goes down?**
After a few failed connections, the system stops trying and sends callers straight to agents until the service recovers. (Ch. 10)

**A5. How many calls can it handle?**
We tested 100 simultaneous calls on two worker processes: 99 of 100 completed, with p95 latency 2.5 s. The pilot is sized for 30, and we scale by adding workers. (Ch. 8)

**A6. How much will it cost per call?**
The variable cost is Google's model. We measured about LKR 16.5 for an unoptimised 3-turn call and target about LKR 4 after optimisation. The pilot measures it on every real call. (Ch. 9)

**A7. Why not build our own model so we don't depend on Google?**
No local model speaks natural Sinhala today. Building one needs data, GPUs and a team, which is only worth it at very high volume. Our design lets us swap the model later without changing anything else. (Ch. 3, 9)

**A8. How long until it is live?**
About two weeks of integration after HUTCH provides the test environment, then a 4–6 week pilot.

**A9. What do you need from us?**
- VMs;
- SIP trunk details;
- retailer API and SMS gateway test access;
- a Google Cloud project;
- data protection approval;
- a pilot retailer group.

See the integration checklist.

**A10. How will we know it's working?**
Through weekly KPIs: containment, identification success, understanding accuracy, latency, zero data errors and cost per call. All of these are visible on the dashboard and in the metrics. (Ch. 11)

**A11. What's your team's capacity?**
Five people. Two developers built and tested this system; the business lead handles the client. The phased scope and standard tools make it supportable. (Ch. 11)

**A12. Can the same system do the customer hotline later?**
Yes. Our competition system's prepaid complaint flows run on the same engine and can use the same phone path.

**A13. Can it do chat as well?**
Yes. Resolve already serves text chat. The retailer app chatbot is Phase 2, using the same identity and functions.

**A14. Why did you choose voice first?**
Retailers use the phone. HUTCH said so in the meeting ("retail would be voice first").

## B. Telephony / network engineer

**B1. How do calls reach your system?**
HUTCH's SBC sends SIP to our Asterisk, identified by IP. We need G.711 A-law and RFC 4733 DTMF. (Ch. 2)

**B2. Why Asterisk and not FreeSWITCH?**
- Widely known.
- Mature PJSIP stack.
- Built-in AudioSocket.
- Small container.
- Published LTS dates.

FreeSWITCH is excellent at very large scale, but streaming needs a third-party module. (Ch. 2)

**B3. Which Asterisk version?**
- **Pilot:** 20.15 LTS. It's the first we verified that forwards DTMF over AudioSocket.
- **Production:** 22 LTS. Asterisk 20 has been security-fix-only since 2026-10-19 and reaches end of life 2027-10-19. Asterisk 22 is fully supported to 2028-10-16.

**B4. What is AudioSocket?**
Asterisk's simple TCP audio interface. Each frame has a 1-byte type, a 2-byte length and a payload: UUID, 8 kHz slin audio, DTMF, hangup or error. One TCP connection per call. (Ch. 2)

**B5. Why not ARI externalMedia?**
It needs us to implement RTP plus a control WebSocket. AudioSocket gives us full-duplex audio and DTMF with far less code. ARI is the upgrade path for richer call control.

**B6. Codec?**
G.711 A-law on the trunk; Asterisk decodes it to signed linear. We never handle G.711.

**B7. How is DTMF handled?**
RFC 4733 from the SBC. Asterisk passes DTMF frames through `Dial(AudioSocket/...)` (the channel driver; the application does not forward them). The worker collects the digits and sends them to Resolve. The model hears silence meanwhile.

**B8. What if the trunk sends in-band DTMF?**
Asterisk can detect it (`dtmf_mode=inband`), with lower reliability. We'd test it in Phase 0.

**B9. Ports and firewall?**
- SIP 5060/udp and RTP 10000–10099/udp from the SBC only.
- Dashboard behind HUTCH's TLS proxy.
- Outbound 443 to Google only.

**B10. NAT?**
Set `external_media_address` and `external_signaling_address` in PJSIP if there's NAT between the SBC and the PBX. `rtp_symmetric` and `force_rport` are already on.

**B11. How do transfers work?**
When the AI leg ends, the dialplan reads the worker's disposition (`hangup`, `transfer:<queue>`, `fallback`) and runs `Queue(retail_agents)`. Production can dial HUTCH's ACD instead, or use SIP REFER if the SBC supports it.

**B12. What if your worker dies mid-call?**
The AudioSocket leg ends, the disposition is unknown, and the dialplan queues the caller to an agent.

**B13. How many channels per Asterisk?**
Hundreds of G.711 bridges per core. The pilot needs 30. The limits are RTP port range and model quota, not CPU.

**B14. Why 8 kHz to 16 kHz? Doesn't that lose quality?**
It can't add back lost frequencies. It only matches the model's input format. Phone audio is narrowband, which is why we measure recognition accuracy in Phase 0.

**B15. Latency budget?**
About 1.8 s typical, from the end of speech to the first reply audio. 0.7 s of that is end-of-speech detection and about 0.7 s is the model starting to speak; our part is under 0.2 s. (Ch. 3)

**B16. Jitter handling?**
- 60 ms playout buffer at the start of each reply.
- Paced 20 ms frames on an absolute clock.
- Asterisk handles RTP jitter on the trunk side.

**B17. Can you record calls?**
We don't store audio. HUTCH can enable `MixMonitor` at the PBX under its own policy.

**B18. Caller ID withheld?**
The call goes straight to an agent, because identification needs the number.

**B19. Can you support SIP over TLS / SRTP?**
Yes. PJSIP supports a TLS transport and SRTP (`media_encryption=sdes`), if HUTCH's SBC requires them.

**B20. How do you pick a worker?**
At random from `VOICE_WORKERS`. Each call is one TCP connection, so it stays on one worker.

## C. Software / integration engineer

**C1. What does Resolve need from our retailer API?**
- Find a retailer by ID;
- get the retailer;
- wallet balance;
- last N transactions;
- PIN reset with an idempotency key.

A proposed REST contract is in `retail_http.py`; we map it to your real API. (Ch. 7)

**C2. Who generates the new PIN?**
Your platform. Resolve never sees it. We request the reset; your platform issues the PIN and sends it by SMS to the registered number.

**C3. What if your request times out after we reset the PIN?**
We retry with the same idempotency key, so you return the first result and no second PIN is issued. If we still can't confirm, we tell the caller we couldn't confirm and transfer them. We never claim success.

**C4. How do Voice and Resolve authenticate?**
HMAC-SHA256 over timestamp, event ID and the body hash, with a ±60 s window. Event IDs are idempotent.

**C5. Why not mTLS or JWT?**
HMAC binds the exact body and prevents replay without PKI. mTLS is a good production addition. (Ch. 5)

**C6. What database? Why not MongoDB?**
PostgreSQL. Constraints, transactions, row locks and `SKIP LOCKED` queues give correctness for audit and actions. The outbox pattern needs the change and the message in one transaction.

**C7. Why no Redis or Kafka?**
They're extra systems to run on-prem, and at this volume PostgreSQL does queueing and idempotency. We'd add them for very high event rates.

**C8. How do you handle concurrency on one call?**
Each event takes a row lock on the call. Events are idempotent by ID.

**C9. How are schema changes managed?**
Alembic, forward-only. A one-shot `migrate` container runs before Resolve, and readiness checks the schema head.

**C10. How do you keep the services' contracts aligned?**
Contract-first docs (v1.4.0). Tests compare DTOs with OpenAPI, and the action registry with the database CHECK, OpenAPI and Voice's list.

**C11. What's the action registry?**
One definition per action: provider operation, label, confirmation modes, feature flag, consequences. Everything is derived from it. (Ch. 7)

**C12. How do you test without our systems?**
A sandbox schema with 20 synthetic retailers. End-to-end tests against PostgreSQL. A simulated speech model.

**C13. How do we integrate SMS?**
Through an `SmsProvider` interface. We'd write an HTTP or SMPP adapter for your gateway. The sandbox writes to an encrypted outbox.

**C14. What language is it written in, and why?**
Python 3.12 with asyncio and FastAPI. It's the team's expertise and has the best Gemini SDK, and our load tests show it is not the bottleneck at this scale.

**C15. How does Python scale with the GIL?**
One process per core, as separate worker containers. (Ch. 7)

**C16. What's in a phone call record?**
Masked number and keyed hash, identity state, intents, keypad steps (digit count only), actions and receipts, tokens, duration and cost.

**C17. Can we get the data into our data warehouse?**
Yes, from PostgreSQL tables or by streaming metrics. Personal data is already minimised.

**C18. How is the dashboard secured?**
Agent session cookies, CSRF on changes, and nginx in front. Metrics are blocked at nginx and IP-restricted.

**C19. What about the CRM side?**
Phase 2: a CRM adapter writing a note per transferred call. The pattern already exists (HubSpot).

**C20. What did testing find that you fixed?**
- Asterisk version and DTMF path;
- silence gaps stalling turn detection;
- late disposition under load;
- seed file in the database init folder;
- readiness revision;
- test-model event order.

(Ch. 7)

## D. Security

**D1. How do you verify the caller?**
Registered number plus keypad retailer ID for reads. Plus an SMS one-time code for a PIN reset. (Ch. 5)

**D2. Caller ID can be spoofed. Isn't that a problem?**
For reads, a spoofer also needs the ID and only hears a balance; that is an accepted risk, and it can be tightened. For a PIN reset, the SMS code and the new PIN go to the real number, which the spoofer doesn't have.

**D3. What about SIM swap?**
The attacker would get both SMS messages. Mitigations: receipts and monitoring now, and a "recent SIM swap" check against HUTCH's systems before resets in production.

**D4. How do you stop brute force?**
3 tries per call, 5 per ID per 30 minutes, 10 per number per hour. Identical failure messages. A 6-digit code with 3 tries.

**D5. Where are PINs stored?**
Only in your platform. Our sandbox stores scrypt hashes. We never store or log typed digits.

**D6. Why scrypt and not bcrypt or Argon2?**
Memory-hard, recommended by OWASP, and in Python's standard library. Argon2id is OWASP's first choice and is equally fine. For 4-digit PINs, lockout is the real defence.

**D7. Can someone trick the AI into revealing data?**
The AI has no access to data or actions. It forwards transcripts and speaks Resolve's replies, and its other speech is dropped. (Ch. 4)

**D8. Can the AI approve a PIN reset if the caller says "yes"?**
No. Only keypad 1, naming the exact proposal ID and hash, before expiry.

**D9. Replay attacks?**
- Signed timestamps (±60 s).
- Idempotent event IDs, with conflicting reuse rejected.
- Proposal hashes and expiry.
- Provider idempotency keys.

**D10. What's logged?**
Masked numbers, digit counts and intents. A redaction filter masks any long digit run and removes PIN or code values.

**D11. Insider risk — who sees what?**
Agents see masked numbers, intents, outcomes and receipts, but no digits or transcripts. Database roles prevent the app from editing receipts and audit rows.

**D12. Is internal traffic encrypted?**
- External: yes (TLS).
- Internal: a private network plus HMAC-signed bodies.
- Production: mTLS recommended.

**D13. What standards did you follow?**
OWASP ASVS principles, the OWASP password-storage guidance, and NIST SP 800-63B's treatment of SMS codes as a restricted authenticator.

**D14. What if your API keys leak?**
Rotate them through environment configuration. Keys are never committed. We found real keys in local development `.env` files and rotation is an open action item. With a HUTCH-owned Google project, HUTCH controls the key.

## E. Data protection / legal

**E1. Does data leave Sri Lanka?**
Voice audio and the reply text go to Google during the call. Identifiers, codes and PINs do not. Nothing is stored abroad by us. (Ch. 6)

**E2. Is that allowed under the PDPA?**
That is HUTCH legal's decision. Key provisions of the PDPA (No. 9 of 2022, amended 2025) take effect on 1 January 2027, with safeguard-based cross-border transfers. We support it with a data processing agreement, minimisation and a HUTCH-owned Google project.

**E3. Who is controller and who is processor?**
HUTCH is the controller; Zeptaz and Google are processors (sub-processors).

**E4. Does Google train on our audio?**
Paid API use under Google's commercial terms is generally not used for training. Confirm the current terms on HUTCH's own account and use the paid tier.

**E5. Do callers know they're talking to AI?**
Yes. The opening says so and offers an agent.

**E6. Retention?**
No audio or transcripts. Call metadata and receipts are kept for an agreed period (suggested 12 months for metadata).

## F. Cost / finance

**F1. What drives cost?**
Model audio tokens, especially spoken output at $12 per million. Context re-sent each turn. Call length.

**F2. Why did you say 23 rupees before and 5–6 now?**
23 included our hosting and infrastructure for a hosted client. 5–6 is the model API cost alone for an efficient call. HUTCH provides the infrastructure here.

**F3. How will you report cost?**
Every call's tokens are priced and stored, shown on the dashboard, and exported as metrics. Weekly report.

**F4. Will prices change?**
Google can change them. The price table is versioned in configuration, and past calls keep their price version.

**F5. Hardware cost?**
Pilot: one 8 vCPU / 16 GB VM, or three small VMs. No GPUs.

## G. AI / speech specialist

**G1. Why Gemini Live and not Whisper + TTS?**
Natural Sinhala and Tamil speech output, lower latency end to end, and one provider. A cascaded design is possible, but Sinhala TTS quality is the gap. (Ch. 3)

**G2. How do you detect the end of a turn on the phone?**
Gemini's automatic activity detection, with 700 ms silence, fed a continuous stream: we fill PBX silence gaps.

**G3. Barge-in?**
Gemini reports an interruption and we flush queued audio immediately.

**G4. How do you handle mixed language?**
Recognition hints for si-LK, en-US and ta-IN. Multilingual keyword rules, including Singlish and Tanglish. The call language changes only on clear evidence.

**G5. How do you prevent hallucinated numbers?**
The model only speaks Resolve's text, under rules to repeat amounts exactly. Ungrounded speech is dropped. Pilot QA samples calls, and an automated spoken-vs-text check is planned.

**G6. Why rules before the model for intent?**
Fast, free, deterministic, and they work offline. The model is used for ambiguous or unknown phrasing, with a closed enum. (Ch. 4)

**G7. How accurate is it?**
On our multilingual test phrases, the rules classify all 17 cases correctly. Real-call accuracy is a pilot KPI, measured per language.

**G8. Why 8 kHz → 16 kHz upsampling with a FIR filter?**
To remove imaging and aliasing. A Kaiser-windowed sinc with state across frames gives about 3 ms delay and no seams. (Ch. 3)

**G9. Context window and session length?**
About 128k tokens with sliding-window compression. Audio sessions default to about 15 minutes, and our calls are capped at 10.

**G10. What would a local model need?**
Labelled Sinhala/Tamil telephone speech, GPUs for low-latency inference, and an ML team. It's worth it at high volume or for data residency.

## H. "Why X and not Y?" quick list

| Question | Short answer |
| --- | --- |
| Asterisk vs FreeSWITCH | Familiar, built-in AudioSocket, LTS dates; FreeSWITCH for thousands of channels |
| AudioSocket vs ARI/RTP | Simplest full-duplex audio + DTMF; ARI when richer call control is needed |
| Gemini Live vs cascaded STT/TTS | Natural Sinhala/Tamil output and lower latency |
| Cloud model vs local model | No natural local Sinhala model today; swappable later |
| Python vs Go | Team skill and SDK; measured capacity is sufficient; scale by processes |
| PostgreSQL vs MongoDB | Transactions, constraints, locks for audit and actions |
| PostgreSQL vs Redis/Kafka | Fewer systems on-prem; transactional outbox; enough at this volume |
| Docker Compose vs Kubernetes | Simple for HUTCH ops; same images move to K8s later |
| HMAC vs JWT/mTLS | Binds the body and stops replay without PKI; mTLS later |
| Keypad vs voice for IDs and codes | Exact, private, never sent to the model |
| SMS OTP vs current PIN | People resetting have forgotten the PIN |
| scrypt vs SHA-256 | Slow, memory-hard hashing for secrets |
| Rules-first intents vs model-only | Speed, cost, determinism; model for the long tail |
| Our resampler vs a library | Libraries buffer ~100 ms; ours ~3 ms and stateful |
| 60 ms uplink chunks vs 20 ms | A third of the messages; CPU per call halved |
| Fake model for load tests vs real | Repeatable capacity without fees; confirm with real model at low load |
