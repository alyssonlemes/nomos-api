from sqlalchemy import Column, DateTime, Integer, String

from app.database import Base

class JurimaiConta(Base):
    """Situação da nossa conta na Juri+, uma linha só. O painel interno lê daqui.

    Perguntar demais sem saldo bloqueia a conta, por isso o painel nunca chama a Juri+.
    """

    __tablename__ = "jurimai_conta"

    id = Column(Integer, primary_key=True)
    # ok, sem_saldo, chave_recusada ou bloqueada
    situacao = Column(String(32), nullable=False)
    saldo_centavos = Column(Integer, nullable=True)
    # Início da situação atual e última resposta da Juri+.
    desde = Column(DateTime(timezone=True), nullable=False)
    conferida_em = Column(DateTime(timezone=True), nullable=False)
