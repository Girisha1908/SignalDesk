"""Quote timestamps: signals.quote_timestamp, the time in the call (e.g.
"00:00:40") where the quote was said, for search_signals answers.

Existing signals are filled in from their source body with the same plain
code log_signal uses (app/services/quotes.py). No AI.

Revision ID: 0006_quote_timestamps
Revises: 0005_monday_digest
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from alembic import op

from app.services import quotes

revision = "0006_quote_timestamps"
down_revision = "0005_monday_digest"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("signals", sa.Column("quote_timestamp", sa.String(12), nullable=True))

    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT s.id, s.quote, src.kind, src.body FROM signals s JOIN sources src ON src.id = s.source_id "
        "WHERE src.kind IN ('call', 'transcript', 'chat') AND src.body IS NOT NULL"))
    for signal_id, quote, kind, body in rows.fetchall():
        stamp = quotes.quote_timestamp(kind, body, quotes.check(quote, body))
        if stamp:
            conn.execute(sa.text("UPDATE signals SET quote_timestamp = :t WHERE id = :id"),
                         {"t": stamp, "id": signal_id})


def downgrade() -> None:
    op.drop_column("signals", "quote_timestamp")
