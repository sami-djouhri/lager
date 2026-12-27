"""Strichcode -> Werk fuer die Erkennung von Filmen

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-11

Owner 2026-11-11: eine eigene Tabelle Strichcode -> tt, gefuellt aus medien,
jeder Buchung und den UPCitemdb-Antworten; das Telefon bekommt die Zeilen mit
Werk und erkennt damit im Keller ohne Netz.
"""

from alembic import op
import sqlalchemy as sa


revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strichcode",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_sub", sa.String(128), nullable=False),  # stempelt das ORM (app/tenant.py)
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("tt", sa.String(20), nullable=True),
        sa.Column("titel", sa.String(200), nullable=True),
        sa.Column("jahr", sa.Integer(), nullable=True),
        sa.Column("quelle", sa.String(12), nullable=False),
        sa.Column("geaendert_am", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_sub", "code", name="uq_strichcode_owner_code"),
    )
    op.create_index("ix_strichcode_owner_sub", "strichcode", ["owner_sub"])


def downgrade() -> None:
    op.drop_index("ix_strichcode_owner_sub", table_name="strichcode")
    op.drop_table("strichcode")
