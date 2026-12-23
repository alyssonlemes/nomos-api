"""Tipos e status de ação com dono.

Os itens sem escritório são os padrões do sistema: todos veem, ninguém altera.
Os criados por um escritório passam a ser só dele.

Revision ID: 0003_catalogo_por_escritorio
Revises: 0002_djen_intimacoes
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_catalogo_por_escritorio"
down_revision: Union[str, None] = "0002_djen_intimacoes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABELAS = ("legal_action_types", "legal_action_statuses")


def upgrade() -> None:
    for tabela in TABELAS:
        op.add_column(tabela, sa.Column("organization_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            f"{tabela}_organization_id_fkey", tabela, "organizations", ["organization_id"], ["id"], ondelete="CASCADE"
        )
        op.create_index(f"ix_{tabela}_organization_id", tabela, ["organization_id"], unique=False)
        # O código deixa de ser único no sistema todo e passa a ser único em cada escritório.
        op.drop_index(f"ix_{tabela}_code", table_name=tabela)
        op.create_index(f"ix_{tabela}_code", tabela, ["code"], unique=False)
        op.create_unique_constraint(f"uq_{tabela}_org_code", tabela, ["organization_id", "code"])
        op.create_index(
            f"uq_{tabela}_padrao_code", tabela, ["code"], unique=True, postgresql_where=sa.text("organization_id IS NULL")
        )


def downgrade() -> None:
    for tabela in TABELAS:
        op.drop_index(f"uq_{tabela}_padrao_code", table_name=tabela)
        op.drop_constraint(f"uq_{tabela}_org_code", tabela, type_="unique")
        op.drop_index(f"ix_{tabela}_code", table_name=tabela)
        op.create_index(f"ix_{tabela}_code", tabela, ["code"], unique=True)
        op.drop_index(f"ix_{tabela}_organization_id", table_name=tabela)
        op.drop_constraint(f"{tabela}_organization_id_fkey", tabela, type_="foreignkey")
        op.drop_column(tabela, "organization_id")
