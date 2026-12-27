"""Inventur je Platz (Stufe 8)

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-14

Owner-Runde 2026-11-01: die Inventur zaehlt Stuecke und Vorrat mit Menge, jede
Abweichung kommt auf die Bestaetigungsliste, nichts wird von selbst gebucht.
"""

from alembic import op
import sqlalchemy as sa


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inventur",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_sub", sa.String(128), nullable=False, server_default="owner"),
        sa.Column("platz_id", sa.Integer(), sa.ForeignKey("platz.id"), nullable=False),
        sa.Column("zustand", sa.String(12), nullable=False, server_default="offen"),
        sa.Column("gesehen_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("abweichungen_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("begonnen_am", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("erledigt_am", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_inventur_owner_sub", "inventur", ["owner_sub"])
    op.create_index("ix_inventur_platz_id", "inventur", ["platz_id"])
    op.create_index("ix_inventur_zustand", "inventur", ["zustand"])


def downgrade() -> None:
    op.drop_table("inventur")
