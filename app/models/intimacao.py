from sqlalchemy import BigInteger, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from app.database import Base


class Intimacao(Base):
    """Comunicação do DJEN (Diário de Justiça Eletrônico Nacional) recebida pela OAB.

    Quando o processo está cadastrado, a intimação também vira andamento e prazo
    do processo (código "djen-<id>") e entra na tela de publicações. Quando não
    está, fica aqui "a vincular", já com o prazo calculado, até o processo ser
    cadastrado.
    """

    __tablename__ = "intimacoes"
    __table_args__ = (
        UniqueConstraint("organization_id", "djen_id", name="uq_intimacao_org_djen"),
        Index("idx_intimacao_org_vinculo", "organization_id", "legal_action_id"),
        Index("idx_intimacao_numero", "organization_id", "numero_processo"),
    )

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    # Advogado do escritório cuja OAB foi intimada.
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    legal_action_id = Column(Integer, ForeignKey("legal_actions.id", ondelete="SET NULL"), nullable=True)
    # Andamento do processo que representa esta intimação (o nosso ou o que a Juri+ já tinha mandado).
    movimento_id = Column(Integer, ForeignKey("processo_movimentos.id", ondelete="SET NULL"), nullable=True)

    djen_id = Column(BigInteger, nullable=False)
    numero_processo = Column(String(20), nullable=False)  # só dígitos
    numero_processo_mascara = Column(String(32), nullable=True)
    sigla_tribunal = Column(String(16), nullable=True)
    tipo_comunicacao = Column(String(64), nullable=True)
    tipo_documento = Column(String(128), nullable=True)
    nome_orgao = Column(String(255), nullable=True)
    nome_classe = Column(String(255), nullable=True)
    data_disponibilizacao = Column(Date, nullable=False)
    texto = Column(Text, nullable=False)
    link = Column(String(1024), nullable=True)

    dias_prazo = Column(Integer, nullable=True)
    data_vencimento = Column(Date, nullable=True)
    prazo_status = Column(String(16), nullable=False)

    # Descartada pelo advogado (não é do escritório, já resolvida etc.).
    descartada_em = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
