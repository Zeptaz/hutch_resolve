# Speech AI fundamentals

## Digital audio in one page

- **Sampling rate:** how many times per second the waveform is measured. By the **Nyquist theorem**, a rate of *f* captures frequencies below *f*/2. Phone audio (8 kHz) keeps up to 4 kHz. Wideband (16 kHz) keeps up to 8 kHz. Gemini's output (24 kHz) keeps up to 12 kHz.
- **PCM16 (signed linear, "slin"):** each sample is a 16-bit integer, little-endian. One second at 8 kHz is 16,000 bytes, so a 20 ms frame is 320 bytes. At 16 kHz, 20 ms is 640 bytes.
- **Companding (G.711):** stores 8 bits per sample on a logarithmic scale. Quiet sounds get more resolution, which gives roughly 12–13-bit quality.
- **Resampling** changes the rate:
  - **Upsampling by L**: insert L−1 zeros between samples, then **low-pass filter** to remove the mirror images.
  - **Downsampling by M**: low-pass filter *first*, then keep every M-th sample.
  - Skipping the filter causes **aliasing**: frequencies above the new Nyquist limit fold back as false tones. Our 24 → 8 kHz path would otherwise fold 6 kHz speech energy into 2 kHz.

### Our resampler

It is a rational **L/M polyphase FIR** filter: a **Kaiser-windowed sinc** with 60 dB stop-band and passband to 3.4 kHz (the phone band).

| Property | Value | Why it matters |
| --- | --- | --- |
| State across frames | Filter history and decimation phase kept per call | 20 ms frames join with no clicks (tested: chunked output equals one-shot output within 2 LSB) |
| Delay | ~3 ms | Block resamplers (we measured soxr's streaming mode) release audio in ~100 ms bursts |
| Cost | ~0.26% of one CPU core per call, both directions | Not a capacity limit |
| Anti-aliasing | A 6 kHz tone into 24 → 8 kHz comes out at RMS < 120 (input ~8,500) | Verified by test |

The removed `twilio_codec.py` from the competition code used linear interpolation with no low-pass filter, plus a continuous μ-law curve that is not real G.711. It would have aliased and mis-coded. Asterisk now does G.711, and our resampler does the rest.

## Voice activity detection, endpointing and barge-in

- **VAD (voice activity detection)** decides whether a frame contains speech.
- **Endpointing** decides when the caller has *finished* a turn, usually after a stretch of silence. Too short and you cut people off mid-sentence; too long and the system feels slow. We use **700 ms**.
- **Who detects:**
  - On the browser path, the browser's VAD sends explicit activity start/end messages (protocol v3).
  - On the phone path there is no client VAD, so **Gemini's automatic activity detection** does it (`client_vad=False`). That is why gap filling matters: if Asterisk sends nothing during silence, Gemini never sees "silence" to end the turn.
- **Barge-in:** the caller talks over the agent. Gemini signals `interrupted`, and the worker drops queued reply audio immediately. In full-duplex mode, `START_OF_ACTIVITY_INTERRUPTS` lets callers interrupt naturally.

## Two architectures for voice agents

| | Cascaded (STT → LLM → TTS) | Native speech-to-speech (Gemini Live, OpenAI Realtime) |
| --- | --- | --- |
| How | Separate speech-to-text, text model, text-to-speech | One model hears audio and produces audio |
| Latency | Sum of three stages (often 1.5–3 s) unless every stage streams | Lower; streaming end to end |
| Quality in Sinhala/Tamil | Depends on the weakest part. Natural Sinhala TTS is scarce. | Natural speech in many languages, including Sinhala and Tamil |
| Control | Easy to inspect each stage | Less visible inside, so it must be constrained from outside |
| Cost | Pay three providers | Pay audio tokens in and out |

**Our choice and why:**
- We use **native speech-to-speech (Gemini Live)**, because natural-sounding Sinhala and Tamil output is the hardest requirement.
- We constrain it from outside:
  - It may only call one tool.
  - It speaks only Resolve's text.
  - Its ungrounded speech is dropped.
  - It never sees keypad data.
- This gives us natural speech while the language model makes no decisions.

## The latency budget

![Latency budget](figures/fig_latency_budget.png)

People expect a reply within about **1–2 s** on a phone call; longer silences feel broken. The budget:
- **0.7 s** endpointing silence (a tunable trade-off);
- **~0.25 s** model tool call;
- **< 0.1 s** Resolve;
- **~0.6–0.9 s** model first audio;
- **0.06 s** jitter buffer.

Measured with the simulated model, p50 was 1.7–1.8 s and p95 2.0 s. Real Gemini numbers come from the pilot.

**Ways to reduce latency further:**
- shorter endpointing for short answers;
- a filler word ("let me check") spoken immediately while Resolve runs;
- shorter replies;
- caching.

## Sinhala and Tamil speech technology landscape (2026)

| Option | STT | TTS | Notes |
| --- | --- | --- | --- |
| Google Gemini Live | Yes (si-LK, ta-IN hints) | Yes, natural | What we use; preview model |
| Google Cloud Speech-to-Text / TTS | Sinhala and Tamil supported | Tamil voices; limited Sinhala | Cascaded alternative |
| Microsoft Azure Speech | Sinhala and Tamil STT | Sinhala (`si-LK`) and Tamil neural voices | Viable cascaded alternative; another cloud |
| OpenAI Whisper (open weights) | Multilingual including Sinhala/Tamil | — | Can run locally (GPU); accuracy on Sinhala phone audio is limited without fine-tuning |
| Meta MMS / SeamlessM4T | Many languages including Sinhala/Tamil | MMS-TTS | Open research models; quality varies |
| Local research (University of Moratuwa, others) | Sinhala ASR datasets and models | Early TTS | Promising long-term path the client mentioned |

**Why not a local model now?** As discussed in the meeting:
- No local model today gives natural-sounding Sinhala speech output.
- Training one needs:
  - large amounts of transcribed Sinhala/Tamil phone audio;
  - GPUs (for training and for serving with low latency);
  - an ML team to maintain it.
- That cost only pays off at very high call volumes.

**The architecture keeps the door open.** The model sits behind one interface in the worker, the Live session. A cascaded local pipeline (local STT + Resolve + local TTS) could replace it without changing Asterisk, Resolve or the dashboard. The `fake` backend proves the interface can be swapped.

**Break-even thinking:** compare the yearly model cost (calls × cost per call) with the yearly cost of GPUs, power and an ML engineer. The pilot's measured cost per call is the input to that comparison.

## Tokens and how audio is billed

- Gemini bills audio at about **25 tokens per second**.
- **Input** includes the caller's audio *and* the conversation context, which is re-sent each turn. That's why long calls cost more per turn, and why context compression and short memory reduce cost.
- **Output** audio is the most expensive part ($12 per million tokens). Short spoken replies are the biggest cost lever.
- Our `UsageMeter` sums Gemini's `usage_metadata` per call, by modality. Resolve prices it with a versioned price table.

## Gemini Live operational limits (verify for HUTCH's project)

- **Session length:** audio-only sessions have a default limit of about 15 minutes. Connections can also be recycled (a "going away" notice arrives about a minute before). Our calls are capped at 10 minutes, and context-window compression is on.
- **Context window:** about 128k tokens; compression uses a sliding window.
- **Concurrency:** concurrent sessions and tokens per minute are limited per project and depend on the usage tier. **This caps pilot capacity.** It must be confirmed and raised on HUTCH's Google project before Phase 1.
- **Preview status:** the model ID is configurable (`GEMINI_LIVE_MODEL`); preview models can change or be retired. The circuit breaker protects callers during outages.

## Questions and model answers

### Why is 8 kHz audio a problem for recognition if we upsample it?
Upsampling only changes the format. Information above 4 kHz was removed by the phone network and cannot be recovered. Recognition must work with narrowband speech, so we test it.

### Why not use the browser path's VAD on the phone?
There is no browser. Asterisk only passes audio. Adding our own VAD would duplicate Gemini's, and the two could disagree. Gemini's server-side detection, fed a continuous stream thanks to gap filling, works and keeps one source of truth.

### Can the model make up a balance?
It can only speak what Resolve returns. Resolve's reply contains the amount read from the platform. The rules tell the model to repeat amounts exactly, and model speech that isn't tied to a Resolve result is dropped. A residual risk remains: the model could misread a number aloud. The pilot's sample review checks this, and the amount also appears on the agent dashboard.

### What if the caller speaks two languages in one sentence?
Gemini gets recognition hints for si-LK, en-US and ta-IN. Resolve's intent rules include Singlish and Tanglish keywords. The call language changes only on clear evidence (`choose_call_language`), so a single English word in a Sinhala sentence does not switch the reply language.
