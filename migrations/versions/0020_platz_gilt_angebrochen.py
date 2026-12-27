"""Platz-Schalter "gilt als angebrochen" (Kuehlschrank)

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-14

Owner 2026-11-14: fuer den Mindestbestand zaehlt nur, was ungeoeffnet im
Vorrat liegt. Was im Kuehlschrank liegt, ist noch da, aber nicht planbar.
Der Schalter gilt auch fuer alle Plaetze darunter.
"""

from alembic import op
import sqlalchemy as sa


revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("platz") as t:
        t.add_column(sa.Column("gilt_angebrochen", sa.Boolean(), nullable=False,
                               server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("platz") as t:
        t.drop_column("gilt_angebrochen")
