"""Cliente da API pública de comunicações do DJEN (CNJ).

Contrato em https://comunicaapi.pje.jus.br/swagger/index.html (djen.yml).
A consulta é gratuita e sem autenticação, mas tem controle de taxa por IP
(cabeçalhos x-ratelimit-*). Ao receber 429, a orientação do CNJ é esperar um
minuto. Usar vários IPs para escapar do limite é tratado como abuso.

O DJEN só atende quem está no Brasil (o CloudFront do CNJ bloqueia outros
países). Se a API roda fora do país, DJEN_PROXY_URL aponta para um proxy
num servidor brasileiro, usado só por este cliente.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from typing import Any, Callable, Iterator
from urllib import error, parse, request

from app.core.config import settings

logger = logging.getLogger(__name__)

TEMPO_LIMITE = 30
ITENS_POR_PAGINA = 100
# Uma busca por OAB raramente passa de algumas páginas; o teto evita laço sem fim.
MAX_PAGINAS = 50
ESPERA_LIMITE_TAXA = 60
# Folga entre chamadas para não encostar no limite (20 por janela).
PAUSA_ENTRE_CHAMADAS = 1.5


class DjenError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


class DjenClient:
    def __init__(
        self,
        base_url: str | None = None,
        dormir: Callable[[float], None] = time.sleep,
        pausa: float = PAUSA_ENTRE_CHAMADAS,
        proxy_url: str | None = None,
    ):
        self._base = (base_url or settings.DJEN_API_BASE).rstrip("/")
        self._dormir = dormir
        self._pausa = pausa
        proxy = settings.DJEN_PROXY_URL if proxy_url is None else proxy_url
        # Sem proxy configurado, nada de proxy do ambiente: o caminho fica explícito.
        self._abrir = request.build_opener(
            request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {})
        ).open

    def comunicacoes_da_oab(self, numero_oab: str, uf_oab: str, inicio: date, fim: date) -> Iterator[dict[str, Any]]:
        """Todas as comunicações em que a OAB aparece, disponibilizadas entre as datas."""
        yield from self._paginar(
            {
                "numeroOab": numero_oab,
                "ufOab": uf_oab.upper(),
                "dataDisponibilizacaoInicio": inicio.isoformat(),
                "dataDisponibilizacaoFim": fim.isoformat(),
            },
            f"OAB {numero_oab}/{uf_oab}",
        )

    def comunicacoes_do_processo(self, numero: str, inicio: date, fim: date) -> Iterator[dict[str, Any]]:
        """Comunicações de um processo (número só com dígitos), disponibilizadas entre as datas."""
        yield from self._paginar(
            {
                "numeroProcesso": numero,
                "dataDisponibilizacaoInicio": inicio.isoformat(),
                "dataDisponibilizacaoFim": fim.isoformat(),
            },
            f"processo {numero}",
        )

    def _paginar(self, filtros: dict[str, Any], rotulo: str) -> Iterator[dict[str, Any]]:
        pagina = 1
        recebidos = 0
        while pagina <= MAX_PAGINAS:
            corpo = self._consultar({**filtros, "pagina": pagina, "itensPorPagina": ITENS_POR_PAGINA})
            itens = corpo.get("items")
            if not isinstance(itens, list) or not itens:
                return
            for item in itens:
                if isinstance(item, dict):
                    yield item
            recebidos += len(itens)
            total = corpo.get("count")
            if len(itens) < ITENS_POR_PAGINA or (isinstance(total, int) and recebidos >= total):
                return
            pagina += 1
        logger.warning("DJEN: %s passou de %s páginas; o resto fica para a próxima busca.", rotulo, MAX_PAGINAS)

    def _consultar(self, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._base}/api/v1/comunicacao?{parse.urlencode(params)}"
        for tentativa in (1, 2):
            if self._pausa:
                self._dormir(self._pausa)
            req = request.Request(url, headers={"Accept": "application/json", "User-Agent": "Nomos/1.0"})
            try:
                with self._abrir(req, timeout=TEMPO_LIMITE) as resposta:
                    return json.loads(resposta.read().decode("utf-8") or "{}")
            except error.HTTPError as exc:
                if exc.code == 429 and tentativa == 1:
                    logger.info("DJEN: limite de requisições; esperando %ss.", ESPERA_LIMITE_TAXA)
                    self._dormir(ESPERA_LIMITE_TAXA)
                    continue
                if exc.code == 403:
                    logger.error(
                        "DJEN recusou a consulta (403). O CNJ bloqueia acessos de fora do Brasil; "
                        "confira DJEN_PROXY_URL."
                    )
                raise DjenError(f"DJEN respondeu {exc.code}.", exc.code) from exc
            except (error.URLError, TimeoutError, ValueError) as exc:
                raise DjenError(f"DJEN indisponível: {exc}", 503) from exc
        raise DjenError("DJEN continua limitando as requisições.", 429)
