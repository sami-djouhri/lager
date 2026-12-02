"""Schritte aus dem Postausgang der Lager-App

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-11

Owner 2026-11-11: einbuchen und lagern im Keller ohne Netz, oben gesendet. Jede
Buchung traegt eine Kennung der App und wird genau einmal ausgefuehrt; die
Antwort bleibt fuer ein zweites Senden stehen, Rueckfragen warten hier auf
„Klaeren“ (App und Web).
"""

from alembic import op
import sqlalchemy as sa


revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "schritt",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_sub", sa.String(128), nullable=False),  # stempelt das ORM (app/tenant.py)
        sa.Column("schluessel", sa.String(64), nullable=False),
        sa.Column("art", sa.String(20), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("anfrage_json", sa.Text(), nullable=False),
        sa.Column("antwort_json", sa.Text(), nullable=True),
        sa.Column("meldung", sa.String(300), nullable=True),
        sa.Column("gescannt_am", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("geaendert_am", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_sub", "schluessel", name="uq_schritt_owner_schluessel"),
    )
    op.create_index("ix_schritt_owner_sub", "schritt", ["owner_sub"])
    op.create_index("ix_schritt_status", "schritt", ["status"])


def downgrade() -> None:
    op.drop_index("ix_schritt_status", table_name="schritt")
    op.drop_index("ix_schritt_owner_sub", table_name="schritt")
    op.drop_table("schritt")
