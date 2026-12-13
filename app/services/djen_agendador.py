"""Busca periódica das intimações do DJEN, dentro do próprio processo da API.

Cada instância da API roda o laço, mas só uma busca por vez acontece: a trava
consultiva do Postgres (pg_try_advisory_lock) fica com quem chegar primeiro, e
as OABs atualizadas há pouco são puladas. Sem Postgres (testes, SQLite local)
o laço não sobe.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import text

from app.core.config import settings
from app.database import SessionLocal, engine
from app.services.djen_service import DjenService

logger = logging.getLogger(__name__)

# Número fixo da trava consultiva usada só por esta busca.
TRAVA_DJEN = 734_211_001
ESPERA_INICIAL = 90  # segundos depois de subir, para não pesar no deploy

_tarefa: Optional[asyncio.Task] = None


def rodar_uma_vez() -> int:
    """Uma rodada completa, se a trava estiver livre. Devolve quantas intimações novas."""
    intervalo = timedelta(hours=settings.DJEN_INTERVALO_HORAS)
    with engine.connect() as conexao:
        if not conexao.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": TRAVA_DJEN}).scalar():
            return 0
        try:
            db = SessionLocal()
            try:
                limite = datetime.now(timezone.utc) - intervalo / 2
                novas = DjenService.capturar_todas(db, buscadas_antes_de=limite)
                if novas:
                    logger.info("DJEN: %s intimações novas.", novas)
                return novas
            finally:
                db.close()
        finally:
            conexao.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": TRAVA_DJEN})
            conexao.commit()


async def _laco() -> None:
    await asyncio.sleep(ESPERA_INICIAL)
    while True:
        try:
            await asyncio.to_thread(rodar_uma_vez)
        except Exception:  # o laço não pode morrer por uma rodada ruim
            logger.exception("DJEN: rodada de busca falhou.")
        await asyncio.sleep(max(settings.DJEN_INTERVALO_HORAS, 0.25) * 3600)


def iniciar() -> None:
    global _tarefa
    if not settings.DJEN_CAPTURA_ATIVA or engine.dialect.name != "postgresql":
        return
    if _tarefa is None or _tarefa.done():
        _tarefa = asyncio.get_running_loop().create_task(_laco())
        logger.info("DJEN: busca automática a cada %s horas.", settings.DJEN_INTERVALO_HORAS)


async def parar() -> None:
    global _tarefa
    if _tarefa is not None:
        _tarefa.cancel()
        try:
            await _tarefa
        except asyncio.CancelledError:
            pass
        _tarefa = None
