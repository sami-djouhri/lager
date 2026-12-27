"""Verliehen an einen Kontakt (Stufe 7b)

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-25

Entscheid 2026-12-25: das Lager speichert nur die Kennung des Kontakts
aus Saganta Kontakte, nie einen Namen. Der Verbleib "verliehen" braucht keine
eigene Spalte (``sache.verbleib`` ist Text), nur das Ziel.
"""

from alembic import op
import sqlalchemy as sa


revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sache") as t:
        t.add_column(sa.Column("verliehen_an", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sache") as t:
        t.drop_column("verliehen_an")
