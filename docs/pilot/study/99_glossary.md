# Glossary

| Term | Meaning |
| --- | --- |
| **ACD** | Automatic Call Distributor: the call-centre system that queues calls to agents |
| **A-law / μ-law** | The two G.711 companding curves (8-bit logarithmic samples); A-law is used in Sri Lanka |
| **Aliasing** | False low tones created when high frequencies are not filtered before downsampling |
| **ANI / CLI** | Automatic Number Identification / Calling Line Identity: the caller's number |
| **ARI** | Asterisk REST Interface: programmatic call control with a WebSocket event stream |
| **Asterisk** | Open-source PBX. LTS releases get 4 years of fixes plus 1 year of security fixes |
| **AudioSocket** | Asterisk's TCP protocol streaming a call's audio, DTMF and hangup to an external server |
| **Barge-in** | The caller speaking over the system; the system stops talking |
| **Circuit breaker** | Stops calling a failing dependency for a while, then probes recovery |
| **Containment** | Share of calls completed without a human agent |
| **Context compression** | Model-side sliding window that drops old turns to keep long sessions within limits |
| **Controller / processor** | Data protection roles: who decides why data is processed / who processes it on their behalf |
| **CSRF** | Cross-Site Request Forgery; prevented with tokens on state-changing requests |
| **DPA** | Data Protection Authority (Sri Lanka); also Data Processing Agreement |
| **DTMF** | Dual-Tone Multi-Frequency: keypad tones; RFC 4733 carries them as RTP events |
| **Endpointing** | Deciding the caller has finished speaking (here, 700 ms silence) |
| **Erlang** | One line in continuous use for an hour; Erlang B sizes lines for a blocking probability |
| **FIR filter** | Finite Impulse Response filter; ours is a Kaiser-windowed sinc low-pass |
| **G.711** | 64 kbit/s, 8 kHz telephone codec |
| **Gemini Live** | Google's real-time bidirectional speech model API over WebSocket |
| **GIL** | Global Interpreter Lock: CPython runs one thread of Python at a time per process |
| **HMAC** | Keyed hash (here SHA-256) proving a message came from a holder of the secret and wasn't changed |
| **Idempotency key** | Identifier making a retried request return the first result instead of repeating the effect |
| **Jitter buffer** | Short delay absorbing uneven arrival of audio packets |
| **LTS** | Long-Term Support release |
| **mTLS** | Mutual TLS: both client and server present certificates |
| **Nyquist** | A sampling rate *f* captures frequencies below *f*/2 |
| **OTP** | One-time password/code, here 6 digits by SMS, valid for 5 minutes |
| **Outbox pattern** | Writing a message to an outbox table in the same transaction as the change it reports |
| **PBX** | Private Branch Exchange: a telephone switch (Asterisk) |
| **PCM / slin** | Pulse-Code Modulation; signed linear 16-bit samples |
| **PDPA** | Sri Lanka's Personal Data Protection Act, No. 9 of 2022 (amended No. 22 of 2025) |
| **PJSIP** | Asterisk's modern SIP channel driver (based on the PJSIP stack) |
| **Prometheus** | Pull-based metrics collection and alerting system |
| **Proposal hash** | SHA-256 over an offer's exact terms; consent must name it |
| **Resolve** | Our decision engine: identity, intents, data access, actions, receipts |
| **RTP / RTCP** | Real-time Transport Protocol for audio packets / its control and quality reports |
| **SBC** | Session Border Controller: the operator's SIP security and normalisation edge |
| **scrypt / Argon2id / bcrypt** | Slow password-hashing functions resistant to brute force |
| **SDP** | Session Description Protocol: negotiates media addresses and codecs in SIP |
| **SIM swap** | Fraud moving a victim's number to an attacker's SIM |
| **SIP** | Session Initiation Protocol: sets up and ends calls |
| **SKIP LOCKED** | PostgreSQL clause letting workers take queue rows without blocking each other |
| **Step-up authentication** | Asking for stronger proof only for riskier actions |
| **Telephony worker** | Our Python process bridging AudioSocket calls to Gemini Live and Resolve |
| **Trust Receipt** | Stored record of an action and its outcome, sealed with a SHA-256 digest |
| **VAD** | Voice Activity Detection |
| **VoLTE / AMR-WB** | Voice over LTE / its wideband (16 kHz) codec |
