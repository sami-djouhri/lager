"""Papierkorb: Geloeschtes 30 Tage zurueckholbar

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-21

Entscheid 2026-11-06: Loeschen heisst in allen Apps Rueckgaengig-Leiste
plus 30 Tage Papierkorb. Eine eigene Tabelle statt einer Loeschmarke, damit keine
Leseroute lernen muss, Geloeschtes auszublenden.
"""

from alembic import op
import sqlalchemy as sa


revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "papierkorb",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_sub", sa.String(128), nullable=False, server_default="owner"),
        sa.Column("art", sa.String(10), nullable=False),
        sa.Column("alte_id", sa.String(64), nullable=False),
        sa.Column("titel", sa.String(300), nullable=False, server_default=""),
        sa.Column("daten", sa.Text(), nullable=False),
        sa.Column("geloescht_am", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_papierkorb_owner_sub", "papierkorb", ["owner_sub"])
    op.create_index("ix_papierkorb_geloescht_am", "papierkorb", ["geloescht_am"])


def downgrade() -> None:
    op.drop_table("papierkorb")
