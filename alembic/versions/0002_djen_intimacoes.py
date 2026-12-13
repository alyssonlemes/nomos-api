"""DJEN: OAB dos advogados, intimações recebidas e busca por processo

Revision ID: 0002_djen_intimacoes
Revises: 0001_baseline
Create Date: 2026-12-13
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_djen_intimacoes"
down_revision: Union[str, None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "advogado_oabs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("numero", sa.String(length=12), nullable=False),
        sa.Column("uf", sa.String(length=2), nullable=False),
        sa.Column("buscado_ate", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "numero", "uf", name="uq_advogado_oab"),
    )
    op.create_index(op.f("ix_advogado_oabs_id"), "advogado_oabs", ["id"], unique=False)
    op.create_index(op.f("ix_advogado_oabs_user_id"), "advogado_oabs", ["user_id"], unique=False)
    op.create_index(op.f("ix_advogado_oabs_organization_id"), "advogado_oabs", ["organization_id"], unique=False)

    op.create_table(
        "intimacoes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("legal_action_id", sa.Integer(), nullable=True),
        sa.Column("movimento_id", sa.Integer(), nullable=True),
        sa.Column("djen_id", sa.BigInteger(), nullable=False),
        sa.Column("numero_processo", sa.String(length=20), nullable=False),
        sa.Column("numero_processo_mascara", sa.String(length=32), nullable=True),
        sa.Column("sigla_tribunal", sa.String(length=16), nullable=True),
        sa.Column("tipo_comunicacao", sa.String(length=64), nullable=True),
        sa.Column("tipo_documento", sa.String(length=128), nullable=True),
        sa.Column("nome_orgao", sa.String(length=255), nullable=True),
        sa.Column("nome_classe", sa.String(length=255), nullable=True),
        sa.Column("data_disponibilizacao", sa.Date(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("link", sa.String(length=1024), nullable=True),
        sa.Column("dias_prazo", sa.Integer(), nullable=True),
        sa.Column("data_vencimento", sa.Date(), nullable=True),
        sa.Column("prazo_status", sa.String(length=16), nullable=False),
        sa.Column("descartada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["legal_action_id"], ["legal_actions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["movimento_id"], ["processo_movimentos.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "djen_id", name="uq_intimacao_org_djen"),
    )
    op.create_index(op.f("ix_intimacoes_id"), "intimacoes", ["id"], unique=False)
    op.create_index(op.f("ix_intimacoes_user_id"), "intimacoes", ["user_id"], unique=False)
    op.create_index("idx_intimacao_org_vinculo", "intimacoes", ["organization_id", "legal_action_id"], unique=False)
    op.create_index("idx_intimacao_numero", "intimacoes", ["organization_id", "numero_processo"], unique=False)

    op.add_column("legal_actions", sa.Column("djen_buscado_ate", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("legal_actions", "djen_buscado_ate")
    op.drop_table("intimacoes")
    op.drop_table("advogado_oabs")
