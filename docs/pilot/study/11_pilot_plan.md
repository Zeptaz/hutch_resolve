# Pilot plan, success measures and roadmap

## Phases

| Phase | Weeks | Work | Done when |
| --- | --- | --- | --- |
| **0. Integration** | ~2 | VMs and network; SIP trunk from the SBC (codec, DTMF, NAT); retailer API adapter mapped to HUTCH's spec; SMS gateway; Gemini project, quota and data agreement; **real-model tests on recorded SI/TA/EN phone calls** | 20 scripted test calls pass on HUTCH infrastructure; recognition accuracy measured |
| **1. Pilot** | 4–6 | A defined retailer group; capped at 30 channels; daily dashboard checks; weekly KPI report | KPIs met; no security incident |
| **2. Extend** | — | More intents (failed reload, commission questions, reversal status), chatbot in the retailer app (same Resolve), CRM case notes on transfer, cost optimisations, automated check that spoken amounts match Resolve | Agreed scope |
| **3. Production** | — | HA VMs, Asterisk 22 LTS, monitoring integration, mTLS, SIM-swap check before PIN reset | Production SLA |

The client asked for phases ("I don't want you to try to do everything in one go"). Voice comes first because retailers use the phone, and the chatbot follows, as agreed in the meeting.

## Success measures

| KPI | Definition | Target | Source |
| --- | --- | --- | --- |
| Containment | Identified callers whose request was completed without an agent | ≥ 60% | Dashboard dispositions |
| Identification success | Callers reaching `VERIFIED_*` among those who try | ≥ 85% | Identity states |
| Understanding accuracy | Correct intent in a reviewed sample, per language | ≥ 90% | Sample review |
| Reply latency | p95, end of speech to first audio | ≤ 2.5 s | `telephony_reply_latency_seconds` |
| Data errors | Wrong balance or transaction spoken; PIN disclosed | 0 | Review + receipts |
| Cost per call | Model cost, LKR | Reported weekly | `hotline_cost_per_call_lkr_24h` |
| Satisfaction | Optional 1–5 keypad survey at the end | Reported weekly | Phase 1 add-on |

### Go / no-go for production

- All targets met for two consecutive weeks.
- No unresolved security finding.
- Measured cost per call within the agreed budget.

## Risk register

| Risk | Likelihood | Impact | Mitigation | Owner |
| --- | --- | --- | --- | --- |
| Recognition accuracy on 8 kHz Sinhala/Tamil | Medium | High | Phase 0 measurement; vocabulary hints; keypad for identifiers; agent fallback | Zeptaz |
| Gemini preview change or outage | Medium | Medium | Configurable model; circuit breaker; agent fallback | Zeptaz |
| Gemini session quota | Medium | High | Confirm and raise before Phase 1 | HUTCH + Zeptaz |
| Retailer API differs or is slow | Medium | Medium | Adapter; timeouts; sandbox for testing | Both |
| SBC interop (DTMF, codec, NAT) | Medium | High | Checklist; early trunk test | HUTCH network |
| Data protection approval | Medium | High | Data agreement; minimisation; HUTCH-owned Google project | HUTCH legal |
| SIM-swap fraud on PIN reset | Low | High | Receipts and monitoring; SIM-swap check in production | HUTCH |
| Small team capacity | Medium | Medium | Phased scope; automated tests; Compose ops | Zeptaz |

## Roadmap after the pilot

- **More intents.** These are configuration in the registry plus Resolve handlers: failed reload investigation (re-using the competition's reconciliation engine), commission statements, reversal status.
- **Chatbot in the retailer mobile app.** The same Resolve service and identity model. Text is cheaper than voice.
- **CRM integration.** Case notes for transferred calls (pattern exists from the HubSpot adapter).
- **Local or in-country model.** Swap the speech model when a natural Sinhala/Tamil model is available. The interface is already isolated.
- **Customer hotline.** The competition's prepaid complaint flows A–F on the same phone path.

## Questions and model answers

### Why only three functions?
They make up the bulk of hotline calls, as HUTCH said in the meeting. They are read-mostly with one controlled change, which makes them a safe way to prove recognition, identity and cost on real traffic.

### What if containment is low?
The dashboard shows where calls drop: identification, understanding, or the request itself. We fix the specific step, for example vocabulary, prompts, or ID entry instructions, and re-measure weekly.

### Who are you as a team, and can you support this?
A five-person startup:
- two developers;
- a business lead;
- design and documentation.

We are in an incubator with full time for client work. The system is built so HUTCH's ops team can run it with standard tools, and the pilot's phased scope matches our capacity.
