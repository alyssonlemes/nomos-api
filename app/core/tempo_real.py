"""Aviso imediato de notificação nova para quem está com o WebSocket aberto.

Quando uma notificação é gravada (commit), as conexões do usuário dela neste
processo acordam na hora e leem o banco. Com mais de um processo da API, o
WebSocket continua lendo o banco a cada poucos segundos, então nada se perde:
só demora até a próxima leitura.
"""

from __future__ import annotations

import asyncio
import threading
from collections import defaultdict
from typing import Iterable

from sqlalchemy import event
from sqlalchemy.orm import Session

_CHAVE_SESSAO = "nomos_notificacoes_novas"


class Sinal:
    """Eventos asyncio por usuário, acordáveis de qualquer thread."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._esperas: dict[int, set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = defaultdict(set)

    def inscrever(self, user_id: int) -> asyncio.Event:
        evento = asyncio.Event()
        with self._trava:
            self._esperas[user_id].add((asyncio.get_running_loop(), evento))
        return evento

    def cancelar(self, user_id: int, evento: asyncio.Event) -> None:
        with self._trava:
            itens = self._esperas.get(user_id)
            if not itens:
                return
            for item in [item for item in itens if item[1] is evento]:
                itens.discard(item)
            if not itens:
                self._esperas.pop(user_id, None)

    def avisar(self, user_ids: Iterable[int]) -> None:
        with self._trava:
            alvos = [item for user_id in set(user_ids) for item in self._esperas.get(user_id, ())]
        for loop, evento in alvos:
            try:
                loop.call_soon_threadsafe(evento.set)
            except RuntimeError:
                # Loop já encerrado (desligando a API).
                pass

    def inscritos(self) -> int:
        with self._trava:
            return sum(len(itens) for itens in self._esperas.values())


notificacoes = Sinal()


@event.listens_for(Session, "after_flush")
def _guardar_destinatarios(session: Session, _flush_context) -> None:
    from app.models.notification import Notification

    destinatarios = {obj.user_id for obj in session.new if isinstance(obj, Notification)}
    if destinatarios:
        session.info.setdefault(_CHAVE_SESSAO, set()).update(destinatarios)


@event.listens_for(Session, "after_commit")
def _avisar_destinatarios(session: Session) -> None:
    destinatarios = session.info.pop(_CHAVE_SESSAO, None)
    if destinatarios:
        notificacoes.avisar(destinatarios)


@event.listens_for(Session, "after_rollback")
def _descartar_destinatarios(session: Session) -> None:
    session.info.pop(_CHAVE_SESSAO, None)
