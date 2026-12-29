"""Platz-Schalter "streng" (Keller wird lueckenlos gefuehrt)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-28

Owner 2026-12-26 (Vorratskonzept, VORRAT_KONZEPT.md): der Keller ist der
Supermarkt der Wohnung und wird streng gefuehrt. Unter einem Platz mit diesem
Schalter (auch in allen Plaetzen darunter) ist jede Packung eine eigene Zeile,
und beim Auslagern geht die mit dem fruehesten MHD zuerst (FEFO).
"""

from alembic import op
import sqlalchemy as sa


revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("platz") as t:
        t.add_column(sa.Column("streng", sa.Boolean(), nullable=False,
                               server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("platz") as t:
        t.drop_column("streng")
