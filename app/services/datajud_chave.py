"""Chave pública do DataJud, renovada sozinha quando o CNJ troca.

A chave é única para todo mundo, e o CNJ avisa que pode trocá-la a qualquer
momento: a vigente fica sempre em https://datajud-wiki.cnj.jus.br/api-publica/acesso.
Usamos a do ambiente até o DataJud recusá-la (401); aí lemos a atual na página
oficial e seguimos com ela até a API reiniciar.
"""

from __future__ import annotations

import html
import logging
import re
import threading
import time
import urllib.request
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

PAGINA_DA_CHAVE = "https://datajud-wiki.cnj.jus.br/api-publica/acesso"
TEMPO_LIMITE = 20
# A página não é consultada de novo antes disso, mesmo que a chave siga recusada.
INTERVALO_MINIMO = 300

_CHAVE = re.compile(r"APIKey\s+([A-Za-z0-9+/]{40,}={0,2})", re.IGNORECASE)

_trava = threading.Lock()
_publicada: Optional[str] = None
_consultada_em: Optional[float] = None


def atual() -> Optional[str]:
    """Chave para a próxima consulta. Sem nada no ambiente, usa a publicada pelo CNJ."""
    return _publicada or (settings.DATAJUD_API_KEY or "").strip() or renovar(None)


def renovar(recusada: Optional[str]) -> Optional[str]:
    """Chave diferente da recusada, ou None se a página não trouxer outra."""
    global _publicada, _consultada_em
    with _trava:
        # Outra requisição pode ter renovado enquanto esta esperava.
        if _publicada and _publicada != recusada:
            return _publicada
        agora = time.monotonic()
        if _consultada_em is not None and agora - _consultada_em < INTERVALO_MINIMO:
            return None
        _consultada_em = agora
        try:
            chave = extrair(_ler_pagina())
        except (OSError, ValueError) as exc:
            logger.warning("DataJud: não foi possível ler a chave atual do CNJ: %s", exc)
            return None
        if not chave or chave == recusada:
            return None
        _publicada = chave
        logger.warning("DataJud: o CNJ trocou a chave pública; usando a que está publicada.")
        return chave


def extrair(pagina: str) -> Optional[str]:
    texto = html.unescape(re.sub(r"<[^>]+>", " ", pagina or ""))
    encontrada = _CHAVE.search(texto)
    return encontrada.group(1) if encontrada else None


def _ler_pagina() -> str:
    requisicao = urllib.request.Request(PAGINA_DA_CHAVE, headers={"User-Agent": "Nomos/1.0"})
    with urllib.request.urlopen(requisicao, timeout=TEMPO_LIMITE) as resposta:
        return resposta.read().decode("utf-8", errors="replace")
