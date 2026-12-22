"""agent outcomes: what the conversation agent saved for each call, plus the kit's N-code on NDR events

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CALL_COLUMNS = [
    sa.Column("outcome", sa.String(40), nullable=True),
    sa.Column("actual_reason_code", sa.String(4), nullable=True),
    sa.Column("fake_attempt", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("emotion", sa.String(20), nullable=True),
    sa.Column("reattempt_date", sa.Date(), nullable=True),
    sa.Column("time_preference", sa.String(20), nullable=True),
    sa.Column("receiver_name", sa.String(100), nullable=True),
    sa.Column("summary", sa.String(300), nullable=True),
    sa.Column("last_attempt_request", sa.Boolean(), nullable=False, server_default=sa.false()),
]


def upgrade() -> None:
    with op.batch_alter_table("call_attempts") as b:
        for col in CALL_COLUMNS:
            b.add_column(col)
    with op.batch_alter_table("ndr_events") as b:
        b.add_column(sa.Column("reason_code", sa.String(4), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ndr_events") as b:
        b.drop_column("reason_code")
    with op.batch_alter_table("call_attempts") as b:
        for col in reversed(CALL_COLUMNS):
            b.drop_column(col.name)
