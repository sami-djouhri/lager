"""Haendlertitel je Strichcode (Staffel, Edition, Discs vorbelegen)

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-13

Owner 2026-11-13: Staffel und Edition moeglichst automatisch, Discs gleich mit.
UPCitemdb nennt sie oft im Haendlertitel („Staffel 3“, „2 Discs“, „Special
Edition“); bisher wurde der beim Bereinigen weggeworfen.
"""

from alembic import op
import sqlalchemy as sa


revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("strichcode") as t:
        t.add_column(sa.Column("haendlertitel", sa.String(300), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("strichcode") as t:
        t.drop_column("haendlertitel")
