"""Per-call model usage and cost for phone calls (retail hotline pilot)."""

from alembic import op

revision = "0015_phone_call_usage"
down_revision = "0014_retail_phone"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE resolve.phone_calls
          ADD COLUMN duration_seconds integer,
          ADD COLUMN prompt_tokens bigint,
          ADD COLUMN response_tokens bigint,
          ADD COLUMN usage jsonb,
          ADD COLUMN cost_usd_micros bigint,
          ADD COLUMN cost_lkr_cents bigint,
          ADD COLUMN price_version text
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE resolve.phone_calls DROP COLUMN duration_seconds, DROP COLUMN prompt_tokens,
          DROP COLUMN response_tokens, DROP COLUMN usage, DROP COLUMN cost_usd_micros,
          DROP COLUMN cost_lkr_cents, DROP COLUMN price_version
    """)
