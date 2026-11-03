# Cost model and pricing

## What costs money per call

| Cost | Who pays | Varies with calls? |
| --- | --- | --- |
| Gemini Live tokens (audio in/out, text) | HUTCH (via its Google project or our invoice) | **Yes, the main variable cost** |
| Gemini text calls (intent fallback) | Same | Slightly (only when rules miss) |
| SMS one-time codes and new-PIN SMS | HUTCH (own gateway) | Yes, PIN resets only |
| VMs, network, power | HUTCH (on-prem) | Step-wise |
| Our service fee | HUTCH | By agreement |

## Token prices (Google list, preview Live model, checked November 2026)

| Direction | Modality | USD per 1M tokens |
| --- | --- | --- |
| Input | Audio (~25 tokens per second) | 3.00 |
| Input | Text (context, snapshots, instructions) | 0.75 |
| Output | Audio | 12.00 |
| Output | Text | 4.50 |

These are third-party listings of Google's table. **Re-check Google's official page before quoting.** Prices are configured as `MODEL_PRICING_JSON`, and every priced call stores the price version used.

### Back-of-envelope for one minute of conversation

- Caller audio: 60 s × 25 = 1,500 tokens × $3/M = **$0.0045**.
- Spoken replies: 30 s × 25 = 750 tokens × $12/M = **$0.009**.
- Context re-sent each turn: a few thousand text tokens × $0.75/M ≈ **$0.002–0.007**.
- Total: about **$0.016–0.02 per minute**, or **LKR 5–6 per minute at 300 LKR/USD**.

*This matches the "5–6 rupees" API figure quoted in the meeting, for an efficient one-minute call.*

## What we measured before and what we will optimise

![Cost](figures/fig_cost.png)

The October cost review measured a 3-turn browser call at **$0.055 (≈ LKR 16.5)**. The causes:

| Cause | Share |
| --- | --- |
| Context re-billed every turn | 45% |
| Spoken audio | 35% |
| Text sent to the voice model | 13% |
| Text model | 7% |

41% of the cost was a spoken answer generated and then discarded. Reductions, cumulative:

| Step | Cost per call | Cut |
| --- | --- | --- |
| Speak once per turn | ~$0.031 | −44% |
| Short spoken replies | ~$0.022 | −61% |
| Send only the reply text | ~$0.020 | −64% |
| Short voice memory | ~$0.015 | −73% |
| Cache prompts, skip easy turns | **~$0.013 (≈ LKR 4)** | **−77%** |

The phone path already does some of this:
- Keypad steps produce no caller audio, because the model hears silence.
- Resolve replies are short and fixed.
- The intent rules avoid text-model calls for common requests.

**The pilot's measured number is the one to price on.**

## How cost is measured in the system

1. During a call the worker's `UsageMeter` sums Gemini's `usage_metadata`: prompt and response tokens, split by AUDIO/TEXT.
2. At hang-up it sends a `usage` event to Resolve.
3. Resolve prices it: tokens × rate per modality, minus cache discount, converted with `LKR_PER_USD`. It stores USD micros, LKR cents, duration and price version on the call.
4. The dashboard shows cost per call. Prometheus exposes `hotline_cost_per_call_lkr_24h` and `hotline_cost_lkr_24h`.

## Pricing the service

What was said in the meeting:
- Our earlier client rate was **LKR 23 per call** "with all the infrastructure", against about LKR 5–6 of API cost.
- HUTCH will **provide the infrastructure**, which removes our hosting cost from the price.

Reasonable structures:

| Model | How | Good for | Risk |
| --- | --- | --- | --- |
| Pilot fee + pass-through | Fixed fee for integration and support; model usage at cost | Pilot, where cost is unknown | Low for both sides |
| Per call | Fee per call handled | Simple | Unhelpful calls still cost HUTCH |
| Per resolved call | Fee only when no agent was needed | Aligns with HUTCH's goal (deflection) | Needs an agreed definition of "resolved" |
| Subscription + usage | Monthly platform fee + model cost | Predictable | Needs volume estimates |

### Value framing (ask HUTCH for their numbers)

The value of a deflected call is the agent cost saved. For example, if an agent handles about 12 calls an hour at a fully loaded cost of LKR X per hour, one deflected call saves LKR X/12. Compare that with the AI cost per call (model + fee).

There are also benefits beyond cost:
- 24/7 availability;
- no queue for simple requests;
- consistent identity checks.

## Local model break-even (for the "will a local model be cheaper?" question)

> Yearly model cost = calls per year × model cost per call.
> Local alternative = GPU servers (purchase ÷ years of use) + power + ML engineering staff + data collection and labelling + quality risk.

At 1 million calls per year and LKR 4–6 per call, cloud model cost is about LKR 4–6 million per year. A local Sinhala/Tamil speech stack with comparable quality needs GPUs, datasets and a team, likely costing more than that at this volume, and it doesn't exist off the shelf today. It becomes attractive at much higher volumes or under a data-residency requirement. Our architecture lets the model be replaced without changing the rest.

## Questions and model answers

### What will a call cost?
The model cost alone for an efficient retail call should be a few rupees. Our October measurement of an unoptimised 3-turn call was about LKR 16.5, and with the planned optimisations about LKR 4. The pilot measures it on every real call and reports it weekly.

### Why can't you give a fixed number now?
Cost depends on how long callers talk, how many turns they take and which language they use, plus Google's prices. Those are pilot measurements. We'd rather show measured cost than promise a guess.

### Who pays Google?
We recommend HUTCH's own Google Cloud project. HUTCH controls the data agreement, quota and billing; we pass through nothing. Alternatively we bill usage at cost.
