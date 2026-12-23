from sqlalchemy import Column, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import relationship

from app.database import Base

class LegalActionStatus(Base):
    """
    Catálogo de status jurídicos de ações.
    Referenciado por LegalAction via legal_status_id.
    """

    __tablename__ = "legal_action_statuses"
    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_legal_action_statuses_org_code"),
        Index("uq_legal_action_statuses_padrao_code", "code", unique=True, postgresql_where=text("organization_id IS NULL")),
    )

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False, index=True)
    code = Column(String(50), nullable=False, index=True)
    description = Column(Text, nullable=True)
    # Vazio: item padrão do sistema, visto por todos e alterado por ninguém.
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)

    legal_actions = relationship("LegalAction", back_populates="legal_status")

    @property
    def padrao(self) -> bool:
        return self.organization_id is None

    def __repr__(self) -> str:
        return f"<LegalActionStatus(id={self.id}, code='{self.code}', name='{self.name}')>"

