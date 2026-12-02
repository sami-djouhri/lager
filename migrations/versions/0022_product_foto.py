"""Foto je Produkt im Vorrat

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-21

Owner 2026-11-01: fuer Lebensmittel reicht ein Foto je Produkt, nicht je
Posten. Dateiname in der Foto-Ablage wie `sache.foto`; `image_url` bleibt fuer
Bilder aus dem Netz (Open Food Facts).
"""

from alembic import op
import sqlalchemy as sa


revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("product") as t:
        t.add_column(sa.Column("foto", sa.String(80), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("product") as t:
        t.drop_column("foto")
