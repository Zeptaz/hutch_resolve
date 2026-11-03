# Retail domain and security

## Identity: who is calling?

![Identity states](figures/fig_identity_states.png)

### Factors

| Factor | Type | Strength | Weakness |
| --- | --- | --- | --- |
| Caller number (ANI / CLI) | Something you have (the SIM) | Free, automatic | **Can be spoofed** on some routes; can be withheld |
| Retailer ID (keypad) | Something you know | Easy to enter | Not secret: printed on receipts, known to staff |
| SMS one-time code to the registered number | Something you have, now | Proves control of the SIM at call time | SIM-swap fraud; SMS delays |
| Wallet PIN | Something you know | Strong if kept secret | The caller has forgotten it, which is why they are resetting it |

### Step-up authentication

Match the assurance to the risk:
- **Reads** (balance, transactions) need number + ID. A spoofer would also need a valid ID, and would learn only a balance. Retailers called from a different phone are sent to an agent.
- **Changes** (PIN reset) also need the **SMS code**. The code goes to the registered number, which a spoofer does not hold. The new PIN *also* goes only to the registered number, so even a successful impostor never hears it.

**Why we don't ask for the current PIN to reset it:** people reset a PIN because they forgot it. Asking for it would block exactly the users the function serves.

**SIM-swap risk.** An attacker who has taken over the retailer's SIM receives both the code and the new PIN. Two mitigations:
- *Pilot:* every reset is receipted and visible on the dashboard, and the retailer platform can notify the retailer through another channel.
- *Production:* ask HUTCH's systems for a **recent SIM swap flag** (a telco-specific signal HUTCH has) and refuse self-service resets within, for example, 72 hours of a swap.

### Lockouts and rate limits

| Limit | Value | Purpose |
| --- | --- | --- |
| Failed ID entries per call | 3 → locked, transfer | Stop guessing within a call |
| Failed checks per retailer ID | 5 in 30 min (across calls) | Stop guessing one ID from many calls |
| Failed checks per caller number | 10 in 60 min | Stop one number trying many IDs |
| Wrong one-time codes per call | 3 → locked, transfer | The 6-digit code has 10⁶ values; 3 tries gives 3×10⁻⁶ success |
| Code lifetime | 5 min | Limits the window |

Failures are stored as **keyed hashes** (HMAC-SHA256 with `RETAIL_SECRET_KEY`) of the number and ID, never the values. We saw the cross-call lockout working during testing: repeated test runs locked a test ID, exactly as an attacker's redials would.

**Uniform replies.** "Unknown ID" and "ID not registered to this number" get the same message, so the line can't be used to find valid IDs (enumeration).

## The PIN reset lifecycle

![PIN reset](figures/fig_seq_pin.png)

1. **Request:** the caller says "I forgot my PIN". The SMS code is sent and the call moves to `AWAITING_OTP`.
2. **Code:** the caller types it, and Resolve compares HMACs in constant time (`hmac.compare_digest`). The call becomes `VERIFIED_STRONG`.
3. **Proposal:** Resolve writes a `retail_actions` row:
   - consequences text;
   - **proposal hash** = SHA-256 over {action ID, call, retailer, action type, consequences, expiry};
   - expiry in 5 min;
   - an **idempotency key** derived from the action ID.

   The reply asks the caller to press 1 or 2 and names the proposal ID and hash in the keypad request.
4. **Decision:** keypad 1 is accepted only if all of these hold:
   - the proposal is still `PROPOSED`;
   - it has not expired;
   - the hash matches;
   - the call is `VERIFIED_STRONG`.

   Keypad 2 declines it.
5. **Execute:** `provider.reset_pin(idempotency_key=…)`. The platform generates the PIN, stores it, and texts it to the registered number. A retry with the same key returns the first result and never issues a second PIN.
6. **Outcome:**
   - `SUCCEEDED`: done.
   - `FAILED` (rejected): nothing changed, transfer.
   - `UNKNOWN` (timeout): "I couldn't confirm", transfer.

   **We never claim success without confirmation.**
7. **Receipt:** a JSON document holding the action, call, masked caller, consequences, proposal hash, `confirmed_by: KEYPAD`, times, status, provider reference and masked delivery number. It is stored with its SHA-256 digest, and the first 8 hex characters are read to the caller as a receipt number.

### Transactional outbox (sandbox provider)

The sandbox changes the PIN hash and queues the SMS **in the same database transaction**. If the process crashes between the two steps, both roll back. This prevents the worst failure: a changed PIN that is never delivered.

Real systems use the same **outbox pattern**: write the message to an outbox table alongside the change, and let a dispatcher deliver it.

## Storing secrets correctly

| Secret | How stored | Why |
| --- | --- | --- |
| Wallet PIN (sandbox) | **scrypt** (N=2¹⁵, r=8, p=1, 16-byte salt) | Memory-hard and slow; a stolen database doesn't reveal PINs quickly |
| One-time code | HMAC-SHA256(secret, call ID + code), cleared when used | Short-lived; a keyed hash is enough and fast |
| Caller number and retailer ID (for matching and lockouts) | HMAC-SHA256 with `RETAIL_SECRET_KEY` | Pseudonymised: matchable, not readable |
| SMS bodies in the sandbox outbox | AES-GCM encrypted (`RETAIL_SECRET_KEY`), plus a redacted copy | Testers can read them; the database alone can't |

**scrypt vs bcrypt vs Argon2 vs plain SHA-256:**
- Plain SHA-256 is far too fast. A 4-digit PIN falls instantly, and even with a salt all 10,000 values are tried in microseconds.
- bcrypt is slow but uses little memory.
- **Argon2id** (winner of the Password Hashing Competition) is the current first choice in OWASP's guidance.
- **scrypt** is also memory-hard, is listed by OWASP, and is in Python's standard library. We used it to avoid a new dependency.

For a 4-digit PIN, **lockout** is the real protection, since 10⁴ values is tiny. Hashing protects against a stolen database.

## Message integrity between services

**HMAC-SHA256 request signing** between Voice and Resolve:
- The signature covers `timestamp.event_id.sha256(body)`.
- Requests outside ±60 s are rejected.
- Event IDs are idempotent: a replay with the same body returns the stored response, and a different body for the same ID is rejected with 409.

| Alternative | Why not now |
| --- | --- |
| mTLS | Strong, but needs PKI and certificate rotation in HUTCH's environment. A good production upgrade alongside HMAC. |
| JWT | Adds key management and claims parsing; HMAC over the exact body also proves the body wasn't changed |
| Shared API key only | Doesn't bind the body or prevent replay |

## Idempotency everywhere

Networks time out. A retry must not repeat an effect.

| Where | Key | Effect |
| --- | --- | --- |
| Voice → Resolve turns, keypad, events | `event_id` | Same body: same stored response. Different body: 409. |
| Resolve → platform PIN reset | `uuid5(action_id)` | One PIN per confirmed offer |
| Sandbox SMS outbox | `(sandbox, idempotency_key)` unique | One message |
| Opening a phone call | `call_id` unique | One `phone_calls` row per call |

## Standards to cite

- **OWASP ASVS** (Application Security Verification Standard): authentication, session management, cryptographic storage, logging without sensitive data.
- **OWASP Password Storage Cheat Sheet**: Argon2id or scrypt, with salts and work factors.
- **NIST SP 800-63B** (digital identity): it treats SMS one-time codes as a *restricted* authenticator, acceptable with awareness of SIM-swap risk. That matches our step-up model and the SIM-swap mitigation above.
- **PCI-DSS** principles (not formally applicable to wallet PINs, but good practice): never store PINs in clear, never log them, limit who sees them.

## Questions and model answers

### Couldn't someone just call from the retailer's number?
Spoofing caller ID is possible on some routes. With the ID, a spoofer could hear the balance; that is the accepted risk for reads. They could not reset the PIN, because the code and the new PIN go to the real number. If HUTCH wants more, we can require the SMS code for transactions too. It's a configuration change in the state machine.

### What if the retailer has changed their phone?
They can't self-serve, because the number doesn't match. They are transferred to an agent, who follows HUTCH's existing process.

### Why does the receipt number have only 8 characters?
It's a reference the caller can read back, not proof. The full 64-character digest is stored and shown on the dashboard. Eight hex characters give 4.3 billion values, enough to find the right receipt.

### What stops a replayed keypad "1"?
Several things:
- The decision must name the proposal ID and hash.
- The proposal must be `PROPOSED` and unexpired.
- The event ID is idempotent, so a replayed request returns the first result.
- A different body with the same event ID is rejected with 409.
- The provider idempotency key prevents a second reset even if everything else failed.
