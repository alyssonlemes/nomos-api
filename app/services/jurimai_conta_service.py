"""Confere de hora em hora se a conta da Juri+ está em dia e grava para o painel interno.

A Juri+ bloqueia a conta que insiste muitas vezes sem saldo. Por isso a conferência
é espaçada, usa a listagem (grátis) e só roda se houver processo acompanhado.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.database import SessionLocal
from app.models.jurimai_conta import JurimaiConta
from app.models.processo_monitoramento import ProcessoMonitoramento
from app.services.jurimai_client import JurimaiClient, JurimaiError

logger = logging.getLogger(__name__)

ESPERA_INICIAL = 60
INTERVALO = 60 * 60
LINHA_UNICA = 1

SITUACAO_POR_ERRO = {401: "chave_recusada", 402: "sem_saldo", 403: "bloqueada"}

_tarefa: Optional[asyncio.Task] = None


def conferir(db: Session, client: JurimaiClient | None = None) -> Optional[JurimaiConta]:
    """Pergunta à Juri+ e grava. Falha de rede ou excesso de pedidos não muda a última situação."""
    if not db.query(ProcessoMonitoramento.id).filter(ProcessoMonitoramento.ativo.is_(True)).first():
        return None
    client = client or JurimaiClient()
    saldo = None
    try:
        client.listar_monitoramentos()
        situacao, saldo = "ok", client.saldo_centavos
    except JurimaiError as exc:
        situacao = SITUACAO_POR_ERRO.get(exc.status_code)
        if situacao is None:
            return None

    agora = datetime.now(timezone.utc)
    conta = db.get(JurimaiConta, LINHA_UNICA)
    if conta is None:
        conta = JurimaiConta(id=LINHA_UNICA, situacao=situacao, desde=agora)
        db.add(conta)
    elif conta.situacao != situacao:
        conta.situacao, conta.desde = situacao, agora
    conta.saldo_centavos = saldo
    conta.conferida_em = agora
    db.commit()
    return conta


def _rodar_uma_vez() -> None:
    with SessionLocal() as db:
        conferir(db)


async def _laco() -> None:
    await asyncio.sleep(ESPERA_INICIAL)
    while True:
        try:
            await asyncio.to_thread(_rodar_uma_vez)
        except Exception:
            logger.exception("Falha ao conferir a conta da Juri+")
        await asyncio.sleep(INTERVALO)


def iniciar() -> None:
    global _tarefa
    if settings.JURIMAI_API_TOKEN and _tarefa is None:
        _tarefa = asyncio.create_task(_laco())


async def parar() -> None:
    global _tarefa
    if _tarefa is None:
        return
    _tarefa.cancel()
    try:
        await _tarefa
    except asyncio.CancelledError:
        pass
    _tarefa = None
