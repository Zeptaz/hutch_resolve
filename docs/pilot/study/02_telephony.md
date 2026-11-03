# Telephony fundamentals and our choices

## The phone network in five ideas

1. **PSTN and mobile networks** carry calls between operators. Inside an operator, voice is now carried over IP (IMS/VoLTE in mobile cores). At the edge of a company's network, calls are handed over as **SIP**.
2. **SIP (Session Initiation Protocol, RFC 3261)** sets calls up and tears them down. It uses text messages such as `INVITE`, `200 OK`, `ACK`, `BYE`, `REFER` and `INFO`. SIP carries no audio. It negotiates *where* the audio goes and *how*, using **SDP** (Session Description Protocol): IP address, port and codec list.
3. **RTP (Real-time Transport Protocol, RFC 3550)** carries the audio. It sends one UDP packet roughly every 20 ms, each with a sequence number and timestamp. **RTCP** reports loss and jitter. Because RTP is UDP, lost packets are not resent; the receiver hides small gaps.
4. **SBC (Session Border Controller).** This is the operator's firewall for SIP. It hides internal topology, normalises SIP, fixes NAT and polices traffic. Our Asterisk talks only to HUTCH's SBC, never to the internet.
5. **SIP trunk vs extension:**
   - A *trunk* is a connection between two systems, often identified by IP address, carrying many calls.
   - An *extension* is one phone that *registers* with a username and password.

   Our PJSIP config has both: an `hutch-sbc` trunk identified by IP, and softphones 6001/6002 for testing.

## Codecs and sample rates

| Codec | Sample rate | Bit rate | Where | Notes |
| --- | --- | --- | --- | --- |
| **G.711 A-law** | 8 kHz | 64 kbit/s | PSTN in Sri Lanka, Europe, most of the world | Logarithmic 8-bit companding; no compression delay |
| G.711 μ-law | 8 kHz | 64 kbit/s | North America, Japan | Same idea, different curve |
| G.722 | 16 kHz | 64 kbit/s | HD Voice on IP phones | "Wideband" |
| AMR-WB | 16 kHz | 6.6–23.85 kbit/s | VoLTE (HD Voice) | Mobile networks; usually transcoded at the SBC |
| Opus | 8–48 kHz | 6–510 kbit/s | WebRTC, browsers | What the browser path effectively uses |

**Narrowband vs wideband:**
- At 8 kHz sampling, only frequencies up to 4 kHz survive (Nyquist), and phone networks filter to about 300–3400 Hz. Consonants like "s" and "f" lose energy, which is why phone audio is harder for speech recognition than a browser microphone.
- Gemini Live takes 16 kHz input. We **upsample** 8 kHz to 16 kHz, but that cannot recreate lost frequencies. It only matches the format.
- The lost frequencies are one reason Sinhala/Tamil recognition on phone audio must be measured in Phase 0.

**Who decodes G.711?** Asterisk. AudioSocket delivers **signed linear 16-bit PCM ("slin")**, so our worker never handles G.711 directly. Asterisk 22 can also deliver 16 kHz `slin16` over AudioSocket, which would skip our upsampling step. For phone audio the gain is small, because the content is still narrowband.

## DTMF: how keypad digits travel

| Method | How | Problem |
| --- | --- | --- |
| In-band | Tones inside the audio | Distorted by compressed codecs; hard to separate from speech |
| **RFC 4733 (formerly RFC 2833) telephone-event** | Separate RTP event packets | Reliable through codecs; the standard on trunks |
| SIP INFO | Digits in SIP messages | Vendor differences |

We require **RFC 4733** (`dtmf_mode=rfc4733`). Asterisk turns these events into DTMF frames. From **Asterisk 20.15** the AudioSocket *channel driver* (`chan_audiosocket`, used through `Dial(AudioSocket/...)`) forwards them to our worker as AudioSocket DTMF frames (type 0x03).

We found in testing that **20.11 does not forward DTMF**. We also found that the `AudioSocket()` *dialplan application*, as opposed to the channel driver, does not either. That is why the dialplan uses `Dial(AudioSocket/...)`.

## IVR vs conversational AI

| | Traditional IVR | Our agent |
| --- | --- | --- |
| Input | Menus: "press 1 for balance" | Natural speech in SI/TA/EN, plus keypad for secrets |
| Logic | Fixed tree | Resolve rules + intent classification |
| Strength | Predictable, cheap | Callers say what they want; multilingual; no menu fatigue |
| Weakness | Menu depth, frustration | Recognition errors, model cost, latency |

**Our design combines both.** Speech is used for *what you want*. The keypad is used for *who you are* and *yes/no to account changes*, because those must be exact and must stay out of the model.

## Agent transfer methods

| Method | How | Our choice |
| --- | --- | --- |
| Queue on our PBX (`Queue()`) | Asterisk rings agent endpoints | Pilot default (`retail_agents`) |
| Dial the existing ACD | `Dial(PJSIP/acd@hutch-sbc)` | Likely in production if agents stay on HUTCH's call-centre platform |
| SIP REFER (blind transfer) | Ask the SBC to transfer the call elsewhere | Possible if HUTCH's SBC/ACD supports it; frees our PBX channel |

Transfer is decided by **disposition**. When the AudioSocket leg ends, the dialplan asks the worker what happened: `hangup`, `transfer:<queue>` or `fallback`. If the worker cannot answer within 2 s, the caller goes to an agent. A failure always becomes "speak to a person", never silence.

## Why Asterisk?

| Option | What it is | Why not (for this pilot) |
| --- | --- | --- |
| **Asterisk** (chosen) | The most widely deployed open-source PBX; mature PJSIP stack; built-in **AudioSocket**; queues | — |
| FreeSWITCH | Open-source soft-switch; strong at high concurrency and media | Audio streaming needs a third-party module (`mod_audio_stream`); smaller ecosystem for us. A good choice at thousands of channels. |
| Kamailio / OpenSIPS | SIP *proxies*/routers, very high throughput | Do not handle media; we would still need a media server |
| LiveKit SIP, Jambonz | Platforms built for AI voice agents | More moving parts (WebRTC SFU, extra services) to run on-prem; less familiar to telecom operations teams |
| Twilio / Vonage / cloud CPaaS | Hosted telephony with media streams | Audio and numbers in a foreign cloud; contradicts HUTCH's on-prem requirement; per-minute fees |
| Direct SIP stack in Python | Write our own SIP/RTP endpoint | Re-implements decades of interop work (NAT, codecs, DTMF, jitter) |

The strongest arguments:
- Asterisk is the PBX telecom engineers are most likely to know.
- It runs in a small container.
- Its LTS releases have published support dates. Asterisk 20: bug fixes until 2026-10-19, security fixes until 2027-10-19. Asterisk 22: full support to 2028-10-16, end of life 2029-10-16.
- That is why we recommend **22 LTS for production**.

## Why AudioSocket?

| Option | How it streams | Trade-off |
| --- | --- | --- |
| **AudioSocket** (chosen) | One TCP connection per call: 3-byte header + payload (UUID, audio, DTMF, hangup, error) | Very simple; one call is one connection, so calls stay on a worker; DTMF included (20.15+) |
| ARI + externalMedia | Asterisk REST Interface controls the call; media goes to an RTP endpoint | Powerful (full call control, events), but we must implement RTP/jitter handling and a separate control WebSocket |
| EAGI | A script reads audio from file descriptor 3 | One process per call; does not scale |
| `mod_audio_stream` (FreeSWITCH) | WebSocket streaming | Third-party module, different PBX |

AudioSocket gives us exactly what we need: a full-duplex 8 kHz stream plus keypad events. It has no RTP to implement, and its protocol fits on one page. ARI is the natural next step if HUTCH later wants richer call control, for example mid-call blind transfers through REFER, or recording control.

## Inside the worker: making phone audio behave

| Problem | What we did |
| --- | --- |
| Gemini wants 16 kHz in; produces 24 kHz out; phone is 8 kHz | Streaming **FIR resampler** (×2 up, ÷3 down) with state carried across frames |
| Model audio arrives in bursts; the phone needs a steady 20 ms clock | **Pacer**: one 320-byte frame every 20 ms on an absolute schedule (no drift), plus a **60 ms jitter buffer** at the start of each reply |
| Caller interrupts (barge-in) | Gemini reports `interrupted`; we **flush** queued audio at once |
| PBX sends nothing while the caller is silent | **Fill gaps with silence**, so the model's end-of-turn detection keeps working (found in Asterisk testing) |
| Keypad entry must not reach the model | Replace caller audio with **silence** while digits are being collected |
| CPU per call | Send caller audio in **60 ms chunks** (a third of the messages): measured CPU per call fell from ~3.7% to ~1.9% of a core |

## Questions and model answers

### Why not let callers say their retailer ID?
Three reasons:
- Digits spoken over 8 kHz audio are the hardest thing to recognise reliably, especially in Sinhala/Tamil.
- Anything spoken goes to the cloud model.
- Anyone nearby hears it.

Keypad digits are exact, stay inside HUTCH, and never reach the model.

### What if a caller's phone sends in-band DTMF?
The SBC normally converts it to RFC 4733. If HUTCH's trunk can only send in-band tones, Asterisk can detect them (`dtmf_mode=inband`), at some cost in reliability. That's a checklist item.

### How many calls can one Asterisk handle?
Asterisk handles hundreds of G.711 calls per core when it is only bridging and decoding. Our pilot needs 30. CPU is not the limit; the RTP port range and the model's concurrent-session quota are.

### Why 20 ms frames?
That's the telephony standard packet time (ptime). It balances latency, since each frame adds 20 ms, against packet overhead.

### What is the jitter buffer for, and what does it cost?
It absorbs uneven arrival of the model's audio, so the caller hears no clicks. It adds 60 ms before each reply starts. Without it, our tests showed twice as many 20 ms gaps.
