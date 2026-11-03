"""Widen the proposal action allow-list for the retail PIN reset action.

The values must equal ``backend.resolve.actions.ACTION_TYPES``; a unit test
compares this constraint with the registry so the two cannot drift.
"""

from alembic import op

revision = "0013_action_registry"
down_revision = "0012_investigation_outcome"
branch_labels = None
depends_on = None

ACTION_CHECK = ("action_type IN ('DEACTIVATE_VAS','SEND_SETTINGS_INSTRUCTIONS','CREATE_REVIEW_TICKET',"
                "'ACTIVATE_PACKAGE','RESET_RETAILER_PIN')")


def upgrade() -> None:
    op.execute("ALTER TABLE resolve.action_proposals DROP CONSTRAINT action_proposals_action_type_check")
    op.execute(f"ALTER TABLE resolve.action_proposals ADD CONSTRAINT action_proposals_action_type_check CHECK ({ACTION_CHECK})")


def downgrade() -> None:
    raise RuntimeError("Proposals may already reference RESET_RETAILER_PIN; narrowing the allow-list is unsafe")
