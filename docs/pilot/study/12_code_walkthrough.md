# Code walkthrough: where to point when someone asks "show me"

Engineers often ask to see the code behind a claim. This chapter maps each claim to the file and function that implements it, so you can open it quickly.

## Voice repository (`hutch_zeptazvoice`)

### `telephony/audiosocket.py`: the wire protocol

- `Kind`: frame types `HANGUP 0x00`, `UUID 0x01`, `DTMF 0x03`, `AUDIO 0x10`, `ERROR 0xFF`.
- `encode(kind, payload)`: 1 byte of type, then a 2-byte big-endian length, then the payload.
- `read_frame(reader)`: reads exactly 3 header bytes plus the payload. It rejects:
  - unknown types;
  - a UUID that isn't 16 bytes;
  - a DTMF payload that isn't one keypad character;
  - audio with an odd byte count.
- Constants: 8 kHz telephone rate, 20 ms frames, 320 bytes per frame.

### `telephony/bridge.py`: `PhoneCallBridge`

This adapts one AudioSocket connection to the transport the live loop expects (`receive`, `send_json`, `send_bytes`, `close`).

| Method | What it does |
| --- | --- |
| `_read_loop` | Reads frames. Audio is resampled 8→16 kHz and collected into 60 ms chunks; during keypad capture it is replaced with zeros. DTMF goes to `_on_digit`; hangup ends the call. |
| `send_bytes` | Model audio (24 kHz) is resampled to 8 kHz into an output buffer (capped at 60 s) |
| `send_json` | Handles the loop's events: `audio_start` (start the jitter buffer), `audio_end` (flush the resampler tail), `interrupted` (drop queued audio), `resolve_result` (arm keypad capture or a transfer), `ended`, errors (mark fallback) |
| `_pace_loop` | Every 20 ms on an absolute schedule: sends one frame once 60 ms is buffered, counts underruns, reports `playback_complete` when a reply has drained, and fills inbound gaps with silence |
| `_on_digit` | `*` clears, `#` submits, max length auto-submits, a decision submits on one key, and `0` outside capture transfers to an agent |
| `_keypad_timer` / `_submit` / `_deliver_keypad` | Timeouts send empty digits. Digits go to Resolve via `send_keypad`, and Resolve's reply is queued to be spoken. |
| `close` | Records the disposition first (`on_close`), drains audio for up to 15 s, sends HANGUP, wakes the loop |

### `telephony/server.py`: the worker

- `TelephonyWorker.handle_connection`: requires a UUID frame first. It waits up to 2 s for the call to be registered, then opens the Resolve phone session, starts the bridge, queues Resolve's opening line, and runs `app.run_call(..., channel="phone", client_vad=False, protocol_version=4)`.
- Control API, restricted to the PBX allowlist:
  - `POST /calls`: form body, returns a plain-text UUID;
  - `GET /calls/{id}/disposition`: waits up to 2 s for a finishing call;
  - `GET /metrics`.

### `app.py`: the live loop (shared by the browser and phone)

- `run_call`: Resolve lifecycle events, the circuit breaker, the Gemini config (phone or browser system instruction and vocabulary), the usage meter, and the fake backend switch.
- `_run_hutch_live_session`: the core loop. Two tasks run side by side:
  - `receive_audio` forwards caller audio and controls to Gemini;
  - `receive_model` handles transcriptions, tool calls, grounded audio, interruptions, the external-reply queue and time limits.
- `_resolve_result_message`: adds `keypad` and `transfer_to` to the result event only for phone replies.

### `core/audio/resample.py`
`_design` builds the Kaiser-sinc filter. `StreamResampler.process` zero-stuffs, filters only the kept outputs using a sliding window, and carries the history and phase forward.

### `core/services/`
- `breaker.py`: closed → open → half-open.
- `usage.py`: sums `usage_metadata` by modality.
- `fake_live.py`: energy-based turn detection, scripted transcripts, tool calls, delayed tone replies, usage reports.

### `adapters/hutch/`
- `contracts.py`: Pydantic models with `extra="forbid"`, including `KeypadRequest`, `TelephonySessionRequest` and `KeypadInputRequest`.
- `client.py`: HMAC-signed calls to Resolve (`open_telephony_session`, `send_keypad`, `send_turn`, events).
- `adapter.py`: system instructions and the phone and browser rule sets (`PHONE_SESSION_RULES`).

### `deploy/asterisk/config/extensions.conf`
The `retail-hotline` context: pick a worker, `CURL` a POST to get the UUID, `Dial(AudioSocket/…)`, `CURL` the disposition, then `Queue` or `Hangup`. The `test-dial` and `test-caller` contexts place calls with no phone.

## Resolve repository (`hutch_resolve`)

### `backend/resolve/services/retail_phone.py`: `RetailPhoneService`

| Function | Role |
| --- | --- |
| `open_call` | Checks the dialed number is a hotline. Creates `phone_calls` (`AWAITING_ID`, masked number, keyed hash). Returns the opening reply with a keypad request. Idempotent by call ID and event ID. |
| `handle_turn` → `_speech` | Lock the call row, then: goodbye ends the call; agent or locked transfers; before identity, the intent is remembered and an ID is asked for; while awaiting the code, re-prompt; an open offer repeats the keypad instruction; service intents go to `_serve`; unclear asks again, and after 2 misses transfers |
| `_serve` | Balance, transactions (count ≤ 10) or `_start_pin_reset`. Provider errors transfer. |
| `handle_keypad` → `_keypad_retailer_id` | Throttle check, provider lookup, keyed-hash comparison of caller and registered number, uniform failure, lockout, then answers any pending intent |
| `_send_otp` / `_keypad_otp` | 6-digit code via `secrets`, stored as HMAC with 5-min expiry, constant-time comparison, 3 tries |
| `_propose_pin_reset` | Consequences from the action registry; SHA-256 proposal hash; `uuid5` idempotency key; reply with a decision keypad |
| `_keypad_decision` | Checks hash, status, expiry and strong verification; PENDING → provider → SUCCEEDED/FAILED/UNKNOWN; receipt + digest |
| `record_lifecycle` | Stores usage, prices it (`call_pricing.price`), marks the end of the call |

### Other files

- **`services/retail_intents.py`:** `_RULES` keyword patterns per intent in five language forms; `classify_by_rules` (prefers the specific intent); `RetailIntentClassifier.classify` (rules, then the model with a closed enum and a 4 s timeout, then the fallback order).
- **`providers/retail.py`:**
  - `hash_pin` / `verify_pin` (scrypt);
  - `RetailWalletProvider` protocol;
  - `PostgresRetailProvider.reset_pin`, which locks the row, generates the PIN, stores its hash and writes the outbox SMS in one transaction;
  - `OutboxSmsProvider` (AES-GCM);
  - `mask_msisdn`, `normalise_msisdn`.
- **`providers/retail_http.py`:** `HttpRetailProvider` with the proposed REST contract and error mapping.
- **`app/telephony_api.py`:** signed `/integrations/telephony/sessions` and `/keypad`; `is_phone_binding`, `phone_turn` and `phone_event` hooks used by `voice_api.py`.
- **`app/phone_api.py`:** agent `/agent/phone-calls` list and detail; `HotlineCollector` for `/metrics`.
- **`actions.py`:** `ActionSpec`, `ACTIONS`, `ActionTypeName`, `investigation_actions`, `provider_operation`, `consequence`.
- **Migrations:** `0013_action_registry.py`, `0014_retail_phone.py` (tables, grants, seed), `0015_phone_call_usage.py`.
- **`scripts/gen_retail_seed.py`:** deterministic synthetic retailers. It prints tester credentials to stderr and never stores them.

### Frontend
`frontend/src/routes/agent/PhoneCalls.tsx` polls every 5 s, shows outcome labels and model cost, and expands a timeline per call. `api/endpoints.ts` holds `phoneApi`.

## Tests to show

| Claim | Test |
| --- | --- |
| Frames join without clicks | `tests/test_telephony.py::test_chunked_resampling_matches_one_shot_without_boundary_clicks` |
| No aliasing | `…::test_downsampling_to_telephone_band_filters_out_aliasing` |
| Keypad silenced for the model | `…::test_keypad_entry_is_silenced_for_the_model_and_sent_to_resolve` |
| Gaps filled | `…::test_silent_pbx_gaps_are_filled_so_the_model_sees_a_continuous_stream` |
| Full retail flow, no secrets stored | `tests/test_retail_phone_postgres_integration.py::test_retailer_checks_balance_and_transactions_then_resets_pin_by_keypad` |
| Uniform failures and lockout | `…::test_wrong_number_or_unknown_id_locks_after_three_tries_and_transfers` |
| Registry consistency | `tests/test_action_registry.py` |
| Breaker | `tests/test_breaker.py` |
| Redaction | `tests/test_log_redaction.py` |
