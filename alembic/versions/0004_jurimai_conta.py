"""Situação da conta da Juri+ para o painel interno.

Revision ID: 0004_jurimai_conta
Revises: 0003_catalogo_por_escritorio
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_jurimai_conta"
down_revision: Union[str, None] = "0003_catalogo_por_escritorio"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "jurimai_conta",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("situacao", sa.String(length=32), nullable=False),
        sa.Column("saldo_centavos", sa.Integer(), nullable=True),
        sa.Column("desde", sa.DateTime(timezone=True), nullable=False),
        sa.Column("conferida_em", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("jurimai_conta")
