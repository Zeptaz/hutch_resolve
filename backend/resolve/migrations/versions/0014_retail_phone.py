"""Retail hotline pilot: synthetic retailer platform (sandbox) and phone-call state (resolve).

Sandbox tables stand in for HUTCH's retailer platform until its API is connected
(RETAIL_PROVIDER=http). Resolve tables hold the state of each phone call: the
identity step (caller number, retailer ID, one-time code), the retail action
lifecycle and its receipt. Retailers are not prepaid subscriber accounts, so
these do not reuse the subscriber-scoped sessions, bindings and cases.
"""

from pathlib import Path

from alembic import op

revision = "0014_retail_phone"
down_revision = "0013_action_registry"
branch_labels = None
depends_on = None

SEED_SQL = Path(__file__).resolve().parents[4] / "database" / "seeds" / "retail_seed.sql"
RETAIL_ACTION_CHECK = "action_type IN ('RESET_RETAILER_PIN')"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sandbox.retailers (
          id uuid PRIMARY KEY,
          sandbox_id uuid NOT NULL REFERENCES sandbox.sandbox_runs(id) ON DELETE CASCADE,
          retailer_code text NOT NULL CHECK (retailer_code ~ '^[0-9]{6,8}$'),
          shop_name text NOT NULL,
          registered_msisdn text NOT NULL CHECK (registered_msisdn ~ '^\\+94[0-9]{9}$'),
          preferred_language text NOT NULL CHECK (preferred_language IN ('en','si','ta')),
          status text NOT NULL CHECK (status IN ('ACTIVE','SUSPENDED')),
          pin_hash text NOT NULL,
          pin_changed_at timestamptz NOT NULL,
          UNIQUE (sandbox_id, retailer_code),
          UNIQUE (sandbox_id, id)
        )""")
    op.execute("""
        CREATE TABLE sandbox.retail_wallets (
          retailer_id uuid PRIMARY KEY REFERENCES sandbox.retailers(id) ON DELETE CASCADE,
          sandbox_id uuid NOT NULL REFERENCES sandbox.sandbox_runs(id) ON DELETE CASCADE,
          balance_minor bigint NOT NULL,
          currency char(3) NOT NULL DEFAULT 'LKR',
          updated_at timestamptz NOT NULL
        )""")
    op.execute("""
        CREATE TABLE sandbox.retail_transactions (
          id uuid PRIMARY KEY,
          sandbox_id uuid NOT NULL REFERENCES sandbox.sandbox_runs(id) ON DELETE CASCADE,
          retailer_id uuid NOT NULL REFERENCES sandbox.retailers(id) ON DELETE CASCADE,
          occurred_at timestamptz NOT NULL,
          kind text NOT NULL CHECK (kind IN ('RELOAD_SALE','COMMISSION','WALLET_TOPUP','REVERSAL')),
          amount_minor bigint NOT NULL,
          counterparty_masked text,
          reference text NOT NULL
        )""")
    op.execute("CREATE INDEX retail_transactions_recent ON sandbox.retail_transactions(sandbox_id, retailer_id, occurred_at DESC)")
    op.execute("""
        CREATE TABLE sandbox.retail_pin_resets (
          id uuid PRIMARY KEY,
          sandbox_id uuid NOT NULL REFERENCES sandbox.sandbox_runs(id) ON DELETE CASCADE,
          retailer_id uuid NOT NULL REFERENCES sandbox.retailers(id) ON DELETE CASCADE,
          idempotency_key uuid NOT NULL,
          status text NOT NULL CHECK (status IN ('SUCCEEDED','FAILED')),
          delivered_to_masked text NOT NULL,
          completed_at timestamptz NOT NULL,
          UNIQUE (sandbox_id, idempotency_key)
        )""")
    op.execute("""
        CREATE TABLE sandbox.sms_outbox (
          id uuid PRIMARY KEY,
          sandbox_id uuid NOT NULL REFERENCES sandbox.sandbox_runs(id) ON DELETE CASCADE,
          msisdn text NOT NULL,
          template text NOT NULL,
          body_redacted text NOT NULL,
          body_encrypted bytea NOT NULL,
          idempotency_key uuid NOT NULL,
          created_at timestamptz NOT NULL,
          delivered_at timestamptz,
          UNIQUE (sandbox_id, idempotency_key)
        )""")

    # Resolve side: one row per inbound phone call. ``id`` is the Voice binding id.
    op.execute("""
        CREATE TABLE resolve.phone_calls (
          id uuid PRIMARY KEY,
          voice_session_id text NOT NULL UNIQUE,
          call_id uuid NOT NULL UNIQUE,
          sandbox_id uuid NOT NULL REFERENCES sandbox.sandbox_runs(id),
          caller_hash text NOT NULL,
          caller_masked text NOT NULL,
          dialed_number text NOT NULL,
          language text NOT NULL CHECK (language IN ('en','si','ta')),
          identity_state text NOT NULL CHECK (identity_state IN
            ('AWAITING_ID','VERIFIED_CALLER','AWAITING_OTP','VERIFIED_STRONG','LOCKED')),
          retailer_id uuid,
          retailer_code_hash text,
          id_attempts integer NOT NULL DEFAULT 0,
          otp_hash text,
          otp_expires_at timestamptz,
          otp_attempts integer NOT NULL DEFAULT 0,
          pending_intent text,
          pending_count integer,
          unclear_turns integer NOT NULL DEFAULT 0,
          version integer NOT NULL DEFAULT 1,
          created_at timestamptz NOT NULL,
          expires_at timestamptz NOT NULL,
          ended_at timestamptz,
          disposition text,
          trace_id text
        )""")
    op.execute("CREATE INDEX phone_calls_caller_recent ON resolve.phone_calls(caller_hash, created_at DESC)")
    op.execute("""
        CREATE TABLE resolve.phone_events (
          id uuid PRIMARY KEY,
          phone_call_id uuid NOT NULL REFERENCES resolve.phone_calls(id),
          event_id text NOT NULL UNIQUE,
          kind text NOT NULL CHECK (kind IN ('OPENING','SPEECH','KEYPAD','LIFECYCLE')),
          request_hash text NOT NULL,
          intent text,
          detail jsonb NOT NULL DEFAULT '{}'::jsonb,
          response jsonb,
          created_at timestamptz NOT NULL
        )""")
    op.execute("""
        CREATE TABLE resolve.retail_identity_failures (
          id uuid PRIMARY KEY,
          caller_hash text NOT NULL,
          retailer_code_hash text,
          reason text NOT NULL,
          created_at timestamptz NOT NULL
        )""")
    op.execute("CREATE INDEX retail_identity_failures_code ON resolve.retail_identity_failures(retailer_code_hash, created_at DESC)")
    op.execute("CREATE INDEX retail_identity_failures_caller ON resolve.retail_identity_failures(caller_hash, created_at DESC)")
    op.execute(f"""
        CREATE TABLE resolve.retail_actions (
          id uuid PRIMARY KEY,
          phone_call_id uuid NOT NULL REFERENCES resolve.phone_calls(id),
          sandbox_id uuid NOT NULL,
          retailer_id uuid NOT NULL,
          action_type text NOT NULL CHECK ({RETAIL_ACTION_CHECK}),
          consequences text NOT NULL,
          proposal_hash text NOT NULL,
          expires_at timestamptz NOT NULL,
          status text NOT NULL CHECK (status IN
            ('PROPOSED','DECLINED','EXPIRED','PENDING','SUCCEEDED','FAILED','UNKNOWN')),
          idempotency_key uuid NOT NULL UNIQUE,
          created_at timestamptz NOT NULL,
          decided_at timestamptz,
          completed_at timestamptz,
          provider_reference text,
          error_code text,
          receipt jsonb,
          receipt_digest text
        )""")
    op.execute("CREATE INDEX retail_actions_call ON resolve.retail_actions(phone_call_id, created_at DESC)")

    op.execute('GRANT SELECT ON sandbox.retailers, sandbox.retail_wallets, sandbox.retail_transactions, '
               'sandbox.retail_pin_resets, sandbox.sms_outbox TO "hutch_resolve_app"')
    op.execute('GRANT SELECT, INSERT, UPDATE, DELETE ON sandbox.retailers, sandbox.retail_wallets, '
               'sandbox.retail_transactions, sandbox.retail_pin_resets, sandbox.sms_outbox TO "hutch_sandbox"')
    op.execute('GRANT SELECT, INSERT, UPDATE ON resolve.phone_calls, resolve.phone_events, '
               'resolve.retail_actions TO "hutch_resolve_app"')
    op.execute('GRANT SELECT, INSERT ON resolve.retail_identity_failures TO "hutch_resolve_app"')
    # Seed values contain timestamps (":00"), which text() would read as bind parameters.
    op.get_bind().exec_driver_sql(SEED_SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Phone-call records are audit history and cannot be downgraded safely")
