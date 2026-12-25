"""Bon bucht ein: gelernte Bon-Kuerzel je Kette, Fingerabdruck am Einkauf

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-25

Owner 2026-12-12 (einkaufsliste der Planung, Aufgabe a6d9cc5f): der geteilte
e-Bon ist das Einbuchen. Kuerzel werden einmal einem Produkt zugeordnet und
dann gelernt; derselbe Bon zweimal geteilt darf nicht zweimal buchen.
"""

from alembic import op
import sqlalchemy as sa


revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bon_kuerzel",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_sub", sa.String(128), nullable=False, server_default="owner"),
        sa.Column("kette", sa.String(20), nullable=False),
        sa.Column("kuerzel", sa.String(120), nullable=False),
        sa.Column("product_id", sa.Integer(),
                  sa.ForeignKey("product.id", ondelete="CASCADE"), nullable=False),
        sa.Column("menge", sa.Float(), nullable=False),
        sa.Column("einheit", sa.String(20), nullable=False),
        sa.Column("geaendert_am", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_sub", "kette", "kuerzel", name="uq_bon_kuerzel_owner_kette"),
    )
    op.create_index("ix_bon_kuerzel_owner_sub", "bon_kuerzel", ["owner_sub"])
    op.create_index("ix_bon_kuerzel_product_id", "bon_kuerzel", ["product_id"])
    op.add_column("einkauf", sa.Column("bon_fingerabdruck", sa.String(64), nullable=True))
    op.create_index("uq_einkauf_owner_bon", "einkauf", ["owner_sub", "bon_fingerabdruck"],
                    unique=True)


def downgrade() -> None:
    op.drop_index("uq_einkauf_owner_bon", table_name="einkauf")
    with op.batch_alter_table("einkauf") as batch:
        batch.drop_column("bon_fingerabdruck")
    op.drop_table("bon_kuerzel")
