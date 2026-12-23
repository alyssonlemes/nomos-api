"""Data de hoje no horário de Brasília.

O servidor roda em UTC. Depois das 21h de Brasília o dia em UTC já é o seguinte,
e um prazo que vence hoje pareceria vencido. O Brasil não tem horário de verão
desde 2019, então o deslocamento é fixo.
"""

from datetime import date, datetime, timedelta, timezone

BRASILIA = timezone(timedelta(hours=-3), "BRT")


def hoje_no_brasil(agora: datetime | None = None) -> date:
    return (agora or datetime.now(timezone.utc)).astimezone(BRASILIA).date()
