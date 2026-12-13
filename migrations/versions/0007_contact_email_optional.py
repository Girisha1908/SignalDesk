"""Contacts may have no email yet: a transcript can name a person without
giving their address. Such a contact is shown in the email preview with
"no email, add one" and is never emailed until a person adds the address.

Revision ID: 0007_contact_email_optional
Revises: 0006_quote_timestamps
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_contact_email_optional"
down_revision = "0006_quote_timestamps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("account_contacts", "email", existing_type=sa.String(320), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM account_contacts WHERE email IS NULL")
    op.alter_column("account_contacts", "email", existing_type=sa.String(320), nullable=False)
