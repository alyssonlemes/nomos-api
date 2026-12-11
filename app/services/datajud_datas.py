"""Leitura das datas que o DataJud devolve.

O mesmo campo chega em formatos diferentes conforme o tribunal: ISO
("2014-10-24T11:32:24.000Z"), compacto ("20141024113224") ou só o dia
("20141024"). Sem tratar o compacto, o processo fica sem data de
ajuizamento e as coletas o descartam.
"""

from datetime import date, datetime
from typing import Any, Optional

FORMATOS = ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S")


def ler_data(valor: Optional[Any]) -> Optional[date]:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, (int, float)):
        valor = str(int(valor))
    if not isinstance(valor, str):
        return None

    valor = valor.strip()
    if not valor:
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    if valor.isdigit():
        for tamanho, formato in ((14, "%Y%m%d%H%M%S"), (8, "%Y%m%d")):
            if len(valor) >= tamanho:
                try:
                    return datetime.strptime(valor[:tamanho], formato).date()
                except ValueError:
                    pass
    for formato in FORMATOS:
        try:
            return datetime.strptime(valor, formato).date()
        except ValueError:
            continue
    return None
