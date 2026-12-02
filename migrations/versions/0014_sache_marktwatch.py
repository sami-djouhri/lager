"""Stand in der Verkaufsstelle Marktwatch an der Sache

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-09

Owner 2026-11-08/09: Knopf „zu Marktwatch" je Sache, Marktwatch meldet den
Verkauf zurueck, das Lager bucht den Abgang (`app/services/verkaufsstelle.py`).
"""

from alembic import op
import sqlalchemy as sa


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sache") as b:
        b.add_column(sa.Column("marktwatch", sa.String(20), nullable=True))
        b.create_index("ix_sache_marktwatch", ["marktwatch"])


def downgrade() -> None:
    with op.batch_alter_table("sache") as b:
        b.drop_index("ix_sache_marktwatch")
        b.drop_column("marktwatch")
