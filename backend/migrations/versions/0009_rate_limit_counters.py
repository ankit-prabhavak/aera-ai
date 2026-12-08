"""shared rate limit counters

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04 02:00:00
"""
from collections.abc import Sequence

from alembic import op

revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # UNLOGGED: counters are disposable, so skip write-ahead logging for speed. After a crash the table is
    # emptied, which only means rate-limit windows start fresh.
    op.execute(
        """
        CREATE UNLOGGED TABLE rate_limit_counters (
            key varchar(200) NOT NULL,
            window_start bigint NOT NULL,
            count integer NOT NULL,
            PRIMARY KEY (key, window_start)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE rate_limit_counters")
