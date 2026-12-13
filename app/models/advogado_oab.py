from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import backref, relationship
from sqlalchemy.sql import func

from app.database import Base


class AdvogadoOab(Base):
    """Inscrição na OAB de um advogado do escritório.

    É por ela que o Nomos busca as intimações no DJEN. Um advogado pode ter
    mais de uma inscrição (suplementar em outro estado).
    """

    __tablename__ = "advogado_oabs"
    __table_args__ = (UniqueConstraint("user_id", "numero", "uf", name="uq_advogado_oab"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    numero = Column(String(12), nullable=False)  # só dígitos, sem zeros à esquerda
    uf = Column(String(2), nullable=False)
    # Até que dia de disponibilização já buscamos no DJEN; a próxima busca começa daí.
    buscado_ate = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship(
        "User",
        backref=backref("oabs", cascade="all, delete-orphan", passive_deletes=True),
    )
