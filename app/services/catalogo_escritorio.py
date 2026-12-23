"""Regra comum aos catálogos de tipos e status de ação.

Item sem escritório é padrão do sistema: todos veem, ninguém altera.
Item com escritório só existe para ele.
"""

from typing import Optional

from sqlalchemy import or_


class ItemPadrao(Exception):
    """Tentativa de alterar um item padrão do sistema."""

    def __init__(self) -> None:
        super().__init__(
            "Este item é padrão do sistema e não pode ser alterado. Crie um novo para o seu escritório."
        )


def visivel(modelo, organization_id: Optional[int]):
    """Filtro: itens padrão e, se houver escritório, os dele."""
    padrao = modelo.organization_id.is_(None)
    if organization_id is None:
        return padrao
    return or_(padrao, modelo.organization_id == organization_id)


def exigir_proprio(item) -> None:
    if item.organization_id is None:
        raise ItemPadrao()
