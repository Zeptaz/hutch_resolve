# Scalability, load testing and sizing

## How many lines do we need? Erlang B

Call centres size lines using **traffic intensity** in **Erlangs**:

> **A (Erlangs) = calls per hour × average call duration (hours)**

One Erlang is one line busy for a full hour. The **Erlang B** formula gives the probability that a call finds all *N* lines busy (blocked) when traffic *A* arrives randomly (Poisson) and blocked calls are lost:

> B(A, N) = (Aᴺ / N!) / Σₖ₌₀ᴺ (Aᵏ / k!)

It is computed with the stable recursion B(A,0)=1, B(A,k) = A·B(A,k−1) / (k + A·B(A,k−1)).

| Busy-hour traffic A | Lines for ≤ 1% blocking |
| --- | --- |
| 2 Erlangs | 7 |
| 5 | 11 |
| 10 | 18 |
| 20 | 30 |
| 40 | 53 |

**Worked example (assumed numbers; ask HUTCH for real ones):**
- 2,000 calls/day.
- 12% of them in the busiest hour, which is 240 calls.
- Average call 2.5 min.
- A = 240 × 2.5/60 = **10 Erlangs**, so **18 lines** for 1% blocking.

That is why the pilot is sized for **30 concurrent calls**: room for 20 Erlangs, or growth.

**Erlang C** (callers wait in a queue rather than being blocked) is used to size *human agents* and waiting times. Use it with HUTCH's agent team for the transfer queue.

## What we measured

**Set-up:**
- Scripted callers speaking the AudioSocket protocol: real-time 20 ms frames, keypad ID, three spoken turns, goodbye.
- Real telephony workers, real Resolve, real PostgreSQL.
- A **simulated speech model**, so we measure our system's cost without model fees. It has realistic delays: 0.6–0.9 s to first audio, plus a tool-call delay.
- Windows 11, 16 threads. The load generator ran on the same machine, so the figures are conservative.

| Concurrent calls | Workers | Completed | p50 / p95 reply latency | Worker CPU mean / p95 (% of one core) | Worker memory | Resolve CPU |
| --- | --- | --- | --- | --- | --- | --- |
| 10 | 1 | 10/10 | 1.78 / 2.02 s | 35 / 55 | 86 MB | 2.6% |
| 25 | 1 | 25/25 | 1.75 / 1.97 s | 47 / 69 | 82 MB | 3.1% |
| 50 | 2 | 50/50 | 1.78 / 2.02 s | 38 / 62 each | 117 MB | 4.7% |
| 100 | 2 | 99/100 | 1.86 / 2.53 s | 60 / 94 each | 129 MB | 7.6% |

![Worker CPU](figures/load_worker_cpu.png)

![Latency](figures/load_latency.png)

**How to read this:**
- One worker process carries **about 25–35 calls** within a 70% p95 CPU ceiling. Near 50 calls per worker, it saturates (p95 94%).
- Latency stays flat until saturation. That is the signature of an I/O-bound system with headroom.
- **Resolve and PostgreSQL are not the bottleneck.** Under 8% of one core at 100 calls.
- Memory is small: about 1 MB per call plus about 40–80 MB per process.

**Two problems the load test found and we fixed:**
1. The call disposition was recorded only after the final lifecycle events reached Resolve. Under load, the PBX asked first, read "pending", and would have sent callers who had said goodbye to an agent. Now it is recorded the moment the call closes, and the endpoint waits up to 2 s.
2. CPU per call was about 3.7% of a core. Sending caller audio in 60 ms chunks instead of 20 ms cut it to about 1.9%.

**A harness limit, not a system limit.** At 50+ calls from a single generator process, the generator itself couldn't keep up with 20 ms timing. We split it across processes. Always check the load generator isn't the bottleneck.

**What the real model changes:**
- The Google SDK's TLS WebSocket per call adds CPU (encryption, JSON framing). Plan with margin, and **re-measure with real Gemini at 10–20 calls in Phase 0**.
- The provider's own latency (first audio) and its **concurrent-session quota** become the main limits.

## Sizing rules

| Resource | Rule | Pilot (30 calls) | Production (~100 calls) |
| --- | --- | --- | --- |
| Telephony worker cores | calls ÷ 25, + 1 spare | 2–3 workers | 5 workers (+N+1 across 2 VMs) |
| Voice VM | 1 vCPU per worker + 1 | 4 vCPU / 8 GB | 2 × 4 vCPU / 8 GB |
| Asterisk | hundreds of G.711 calls per core when bridging | 2 vCPU / 4 GB | 4 vCPU / 8 GB, active/standby |
| Resolve | < 0.1 core per 10 calls | 2 vCPU | 2 × 4 vCPU (HA) |
| PostgreSQL | light writes (a few rows per turn) | 2 vCPU / 8 GB / 200 GB | 8 vCPU / 32 GB / 500 GB + replica |
| Bandwidth to Google | ~16 kHz PCM up (~256 kbit/s raw, plus overhead) and 24 kHz down per call | ~15–20 Mbit/s peak | ~50–60 Mbit/s peak |
| RTP ports | 2 per call leg | 100 (10000–10099) | widen to 1000+ |

**Bandwidth to Google, worked out:**
- 16 kHz × 16 bit = 256 kbit/s up, raw.
- 24 kHz × 16 bit = 384 kbit/s down, but only while speaking.
- Base64 and JSON framing add about a third.
- 30 calls ≈ 30 × (0.34 Mbit/s up + ~0.25 Mbit/s average down) ≈ **18 Mbit/s** peak.

## Horizontal scaling and availability

- **Workers:** add containers and list them in `VOICE_WORKERS`. The dialplan picks one at random per call. Calls are pinned to their worker by the TCP connection. A worker crash ends its calls; the dialplan then gets no disposition and queues those callers for agents.
- **Resolve:** stateless apart from the database, so run two or more behind a load balancer.
- **PBX:** active/standby pair; the SBC fails over between their addresses.
- **Model provider:** a circuit breaker per worker (3 failures in 60 s → fail fast for 30 s → one probe call).

## Questions and model answers

### Why test with a fake model?
To measure *our* system's capacity without paying for thousands of model calls, and to make results repeatable. The fake behaves like Gemini at the interface: it emits transcriptions, makes the tool call, and streams audio with realistic delay. We then confirm with the real model at low concurrency.

### Can you guarantee 100 concurrent calls?
Our software handled 100 on two worker processes in a test. In production, the limit will be the Gemini session quota and real model latency, which the pilot measures. We size with margin and scale by adding workers.

### What happens at overload?
Asterisk can be capped per worker. If a worker is saturated, latency rises first. The pilot cap (30 channels), plus queue fallback, keeps callers from waiting in silence.

### Where's the bottleneck in production?
In order: provider quota and latency, then worker CPU (Python audio handling), then Asterisk RTP ports. Resolve and PostgreSQL have large headroom.
