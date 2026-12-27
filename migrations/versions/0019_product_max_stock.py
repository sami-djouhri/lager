"""Hoechstbestand je Produkt (Auffuellen bis Ziel)

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-14

Owner 2026-11-14: der Mindestbestand sagt, wann gekauft wird, der
Hoechstbestand, bis wohin. Bisher schlug die Einkaufsliste nur die Menge bis
zum Minimum vor; nach dem Einkauf stand man genau darauf, und der naechste
Verbrauch loeste den naechsten Vorschlag aus. Einheit ist `min_stock_unit`.
"""

from alembic import op
import sqlalchemy as sa


revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("product") as t:
        t.add_column(sa.Column("max_stock", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("product") as t:
        t.drop_column("max_stock")
