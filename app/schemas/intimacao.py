from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class OabCreate(BaseModel):
    numero: str = Field(..., min_length=1, max_length=20, description="Número da inscrição, com ou sem pontos")
    uf: str = Field(..., min_length=2, max_length=2, description="UF da seccional, ex.: SP")


class OabResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: str
    uf: str
    buscado_ate: Optional[datetime] = None
    created_at: Optional[datetime] = None


class IntimacaoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: Optional[int] = None
    legal_action_id: Optional[int] = None
    numero_processo: str
    numero_processo_mascara: Optional[str] = None
    sigla_tribunal: Optional[str] = None
    tipo_comunicacao: Optional[str] = None
    tipo_documento: Optional[str] = None
    nome_orgao: Optional[str] = None
    nome_classe: Optional[str] = None
    data_disponibilizacao: date
    texto: str
    link: Optional[str] = None
    dias_prazo: Optional[int] = None
    data_vencimento: Optional[date] = None
    prazo_status: str
    descartada_em: Optional[datetime] = None
    created_at: Optional[datetime] = None


class IntimacaoListResponse(BaseModel):
    total: int
    a_vincular: int
    intimacoes: list[IntimacaoResponse]


class IntimacaoVincular(BaseModel):
    legal_action_id: int


class BuscaIntimacoesResponse(BaseModel):
    novas: int
    oabs: int
