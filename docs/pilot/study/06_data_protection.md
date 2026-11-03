# Data protection and compliance

> This chapter explains the engineering position. Legal conclusions belong to HUTCH's legal and compliance team. Always say so in a meeting.

## Sri Lanka's Personal Data Protection Act

- **Act:** Personal Data Protection Act, **No. 9 of 2022**, amended by the **Personal Data Protection (Amendment) Act, No. 22 of 2025**. Sri Lanka was the first South Asian country to pass comprehensive privacy legislation.
- **Timing:** Extraordinary Gazette **No. 2498/16 (22 July 2026)** appointed **1 January 2027** as the effective date for key provisions. These include processing obligations (Part I) and controller and processor duties (Part III). The **Data Protection Authority (DPA)** is issuing rules and directives; a cross-border transfer directive was still in draft when we checked.
- **Cross-border transfers:** the 2025 amendment *replaced* Section 26. The 2022 "adequacy" approach was removed in favour of safeguard-based transfers.

**What this means for the pilot:**
- The pilot runs before 1 January 2027, but production will run after it. Design for compliance now.
- **HUTCH is the controller** (it decides why retailer data is processed).
- **Zeptaz and Google are processors** for this processing. Contracts (a data processing agreement) should cover:
  - the purpose;
  - security measures;
  - sub-processors (Google);
  - retention;
  - breach notification;
  - cross-border transfer safeguards.

## What personal data flows where

| Data | Source | Where processed | Leaves Sri Lanka? | Stored |
| --- | --- | --- | --- | --- |
| Caller's voice | Retailer | Worker (memory) → **Gemini** | **Yes** (Google) | Not stored by us |
| Reply text (may include balance, transactions) | Resolve | Gemini speaks it | **Yes** | Not stored by us as text |
| Caller number | SBC | Asterisk, worker (memory), Resolve | No | Masked + keyed hash only |
| Retailer ID, OTP, PIN | Keypad / platform | Worker → Resolve → platform | **No** (model hears silence) | Never (digit count only) |
| Balance, transactions | Platform | Resolve | Only inside the reply text above | Not copied into our database |
| Call metadata (time, intents, outcome, cost) | System | Resolve | No | Yes, for operations and audit |

**Data minimisation in our design:**
- Keypad data is kept out of the cloud.
- Logs mask numbers. A redaction filter is installed in every service, as a backstop to code that already masks.
- No transcripts or audio are stored.
- Receipts contain masked numbers only.

## Points to settle with HUTCH

1. **Data processing agreement** between HUTCH and Zeptaz. HUTCH's approval of Google as a sub-processor, ideally under **HUTCH's own Google Cloud agreement and project**, which gives HUTCH direct control and billing.
2. **Google's data use.** Paid Gemini API usage under Google's commercial terms is generally not used to train models, unlike free-tier use. Confirm the current terms for HUTCH's account, and that the paid tier is used. (The competition key was on the free tier until billing was enabled.)
3. **Transparency to callers.** The opening line says the call is answered by an AI assistant and that callers can ask for an agent. HUTCH may add a short privacy notice or website link.
4. **Retention.** How long to keep call records and receipts. We suggest receipts for as long as HUTCH keeps wallet records, and call metadata for 12 months. Configurable.
5. **Rights requests.** Call records are keyed by a pseudonymous caller hash. On a verified request, Resolve can find a retailer's calls by computing the same hash.
6. **Breach response.** Who is notified, and how fast. Contacts are in the integration checklist.

## Security measures to describe (they map to "appropriate technical and organisational measures")

- Network isolation: only the SBC can reach SIP; only the proxy can reach the dashboard; only Google is reached outbound.
- Encryption in transit:
  - TLS to Google and to HUTCH APIs.
  - HMAC-signed calls inside the stack.
  - The internal HTTP between containers on the private network should become TLS or mTLS in production.
- Access control: agent accounts, sessions with CSRF protection, a PBX-only control API, and IP-restricted metrics.
- Pseudonymisation and hashing as described in chapter 5. Encrypted sandbox outbox.
- Audit: append-only events per call, and receipts with digests.
- Backups and restore tests (install guide).

## Questions and model answers

### Does customer data leave the country?
Voice audio and the reply text being spoken go to Google's Gemini service. Retailer IDs, codes and PINs do not; the model hears silence while they are typed. Account data stays in HUTCH systems, and we don't copy balances or transactions into our database. Everything else runs on HUTCH's servers.

### Can we avoid sending audio abroad?
Only with a local speech model. None gives natural Sinhala output today (chapter 3). Our design isolates the model behind one interface, so a local or in-country model can replace it later without changing the rest.

### Is the PDPA in force?
The Act was passed in 2022 and amended in 2025. The Gazette of 22 July 2026 brings key provisions into effect on 1 January 2027. We design for it now; HUTCH's legal team should confirm the obligations.

### Do you record calls?
No. We don't store audio or transcripts. If HUTCH requires recording, for example for quality checks, it can be enabled at the PBX (Asterisk `MixMonitor`) under HUTCH's retention policy. That would need a caller notice.
