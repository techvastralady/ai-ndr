"""scope: Hindi, English, Hinglish only (owner decision 2026-12-22)

Gujarati is out of scope. Brand defaults, campaign languages and customer language preferences that were 'gu'
become 'hi' (calls are made in Hindi/Hinglish). Dataset items keep their recorded language: frozen dataset
versions are immutable history.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # campaigns/customers have FORCE ROW LEVEL SECURITY: without the system bypass a non-superuser owner
        # would update zero rows silently. Scoped to this migration's transaction only.
        op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("UPDATE brands SET default_language = 'hi' WHERE default_language = 'gu'")
    op.execute("UPDATE campaigns SET language = 'hi' WHERE language = 'gu'")
    op.execute("UPDATE customers SET preferred_language = 'hi' WHERE preferred_language = 'gu'")


def downgrade() -> None:
    # Irreversible by design: we cannot know which rows were Gujarati before. Nothing to undo structurally.
    pass
