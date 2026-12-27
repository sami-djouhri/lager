"""Weitere Bilder und Discs am Stueck

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-10

Owner 2026-11-10: zum Vorschaubild (`foto`, bleibt der Platz „vorne“) feste
weitere Bildplaetze je Stueck, jeder ersetzbar (`bilder_json`: Platz ->
Dateiname). Dazu bei Filmen die Zahl der Discs und welche davon fehlen
(`discs`, `discs_fehlen_json` als Liste der Nummern).
"""

from alembic import op
import sqlalchemy as sa


revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sache") as b:
        b.add_column(sa.Column("bilder_json", sa.Text(), nullable=True))
        b.add_column(sa.Column("discs", sa.Integer(), nullable=True))
        b.add_column(sa.Column("discs_fehlen_json", sa.String(80), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sache") as b:
        b.drop_column("discs_fehlen_json")
        b.drop_column("discs")
        b.drop_column("bilder_json")
