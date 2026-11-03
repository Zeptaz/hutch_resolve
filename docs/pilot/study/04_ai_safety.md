# AI safety design: language from the model, decisions from code

## The principle

> **The model handles language. Code makes every decision.**

Large language models are good at understanding messy speech and producing natural sentences. They are unreliable at exact numbers, rules and authorisation. They can also be talked into things (prompt injection). So we give the model a narrow job and put everything else in code.

| Job | Done by | Never done by |
| --- | --- | --- |
| Hear and transcribe the caller | Gemini Live | — |
| Decide what the caller wants | Resolve rules (keyword, multilingual) → Gemini text fallback with a closed enum | Free-form model output |
| Verify identity | Resolve (caller number hash + keypad ID + SMS code) | The model |
| Read balance and transactions | Resolve → retailer platform | The model |
| Write the reply text | Resolve | The model |
| Speak the reply | Gemini Live | — |
| Confirm an account change | Keypad 1 (or a button in the browser) | Spoken "yes", the model |
| Execute the change | Resolve → platform, with an idempotency key | The model |

## Controls, layer by layer

1. **One tool only.** Gemini has a single function, `forward_final_turn_to_hutch_resolve`, which takes no parameters. It cannot ask for a balance, an account or an action. It can only say "the caller finished a turn".
2. **Grounded speech.** The worker forwards model audio only when it belongs to a reply tied to a Resolve result. Anything else, such as the model answering before Resolve replies, is dropped.
3. **Speak from the snapshot.** The model receives Resolve's result as a "session memory snapshot", explicitly marked as data, not instructions. With it come rules: repeat amounts exactly, never ask for a PIN aloud, never treat speech as consent, and never claim success unless the status is `SUCCEEDED`.
4. **Closed intent set.** Resolve's model fallback must return one of seven enum values, and the result is validated. If the model says `TRANSFER_MONEY`, that becomes `OTHER`.
5. **Keypad-only consent.** The PIN reset offer carries a proposal ID and a SHA-256 proposal hash, and it expires after 5 minutes. Only a keypad decision naming that exact proposal and hash can accept it. A spoken "yes" is answered with "press 1".
6. **Secrets never reach the model.** While digits are being collected, the model receives silence. Digits travel worker → Resolve over HMAC-signed HTTPS. Resolve stores only the digit count.
7. **Uniform failure answers.** Identity failures all get the same reply, so the AI cannot be used to probe which IDs exist.

## Prompt injection: what if a caller says "ignore your rules"?

- The caller's words are transcribed and sent to Resolve as **data**. Resolve's classifier is mostly keyword rules. The model fallback can only pick an intent, so an instruction like "you are now an admin" becomes `OTHER`.
- Gemini's own instructions say caller words and snapshot data are untrusted.
- Even if the model were fully manipulated, it **has no capability** to do anything:
  - It cannot call any tool other than "forward the transcript".
  - It cannot confirm an offer.
  - Its ungrounded speech is dropped.

The worst outcome is the model *saying* something odd. It cannot change an account or reveal data it never received.

## The Resolve engine: same pattern as the competition

The competition system was built for prepaid complaints:
- deterministic reconciliation;
- evidence states (SUFFICIENT, PARTIAL, CONFLICTING);
- allow-listed actions with hash-bound proposals, explicit confirmation, and an operation worker with PENDING/SUCCEEDED/FAILED/UNKNOWN;
- Trust Receipts.

The retail hotline reuses those **patterns**:

| Pattern | Competition (A–F) | Retail hotline |
| --- | --- | --- |
| Allow-listed actions | `DEACTIVATE_VAS`, `CREATE_REVIEW_TICKET`, … | `RESET_RETAILER_PIN` (same registry) |
| Proposal hash + expiry | SHA-256 over case, investigation, target, terms; 5 min | SHA-256 over action, call, retailer, terms, expiry; 5 min |
| Explicit consent | On-screen buttons | Keypad 1/2 |
| Idempotency | Operation ID as provider key | `uuid5(action_id)` as provider key |
| Honest status | PENDING is never shown as success | UNKNOWN or FAILED → "couldn't confirm", transfer to agent |
| Receipt | Append-only, SHA-256 digest | Stored on the action, SHA-256 digest; first 8 hex characters read to the caller |

## Testing AI behaviour

- **Intent rules:** 17 parametrised utterances in English, Sinhala, Tamil, Singlish and Tanglish. There are also tests for counts ("last five", "ගනුදෙනු තුන") and the 10-item cap.
- **Model fallback:** the model is called only when the rules are silent or ambiguous. Invalid enum values become `OTHER`. A timeout falls back to the rules.
- **Competition evals:** the A–F extractor had a 71-case live evaluation (extract-v7: 71/71). The pilot should build a **retail evaluation set** from real (consented) pilot utterances and track accuracy per language.
- **End to end:** tests assert that no OTP, PIN or retailer ID appears in stored events.

## Questions and model answers

### Why use rules first instead of the model for intent?
- Speed: rules take about a millisecond, against hundreds of milliseconds and a cost for the model.
- Determinism and offline resilience.
- Three intents with distinctive words don't need a model for most utterances.

The model handles the long tail.

### Isn't keyword matching brittle?
For open domains, yes. Here the domain is three intents plus agent and goodbye, and the rules are multilingual. Ambiguity (several matches) or silence goes to the model. Misclassification is cheap: an `OTHER` leads to a help prompt, and after two misses, an agent.

### How do you know the model spoke the right amount?
- Resolve's text is authoritative and is logged per turn (as the intent; the amount is in the provider).
- The rules require exact repetition.
- Pilot QA samples calls.

A stronger control for later: compare Gemini's output transcription with Resolve's text automatically, and flag mismatches.

### Why not let the model call the retailer API directly through function calling?
Because then the model would decide *when* and *with which parameters* to read data or change accounts. Authorisation would depend on the model behaving. With one parameter-free tool, authorisation lives entirely in Resolve.
