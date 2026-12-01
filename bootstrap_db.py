"""
Prepara o banco antes de subir a API.

A migration inicial do projeto é vazia: o schema original foi criado com
create_all, e as migrations seguintes só alteram tabelas que já existiam.
Por isso, num banco zerado, `alembic upgrade head` falha logo na segunda
migration.

Este script resolve isso:
- banco vazio: cria o schema a partir dos models, insere os catálogos
  globais (tipos e status de ação) e marca o Alembic como `head`;
- banco existente: roda `alembic upgrade head` normalmente.
"""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

import app.models  # noqa: F401
from app.database import Base, engine

# Mesmos valores das migrations a1b2c3d4e5f6 e b7c8d9e0f1a2.
DEFAULT_TYPES = [
    ("labor", "Trabalhista"),
    ("civil", "Cível"),
    ("criminal", "Criminal"),
    ("admin", "Administrativa"),
    ("tax", "Tributária"),
    ("commercial", "Comercial"),
    ("family", "Família"),
    ("real_estate", "Imóvel"),
    ("other", "Outra"),
]

DEFAULT_STATUSES = [
    ("pre_trial", "Pré-processual"),
    ("filing", "Ajuizamento"),
    ("litigation", "Contencioso"),
    ("execution", "Execução"),
    ("appeal", "Recurso"),
    ("finalized", "Finalizado"),
    ("archived", "Arquivado"),
]


def _alembic_config() -> Config:
    return Config(str(Path(__file__).resolve().parent / "alembic.ini"))


def _is_fresh_database() -> bool:
    tables = set(inspect(engine).get_table_names())
    if "legal_actions" in tables:
        return False
    if "alembic_version" in tables:
        with engine.connect() as conn:
            if conn.execute(text("SELECT 1 FROM alembic_version LIMIT 1")).first():
                return False
    return True


def _seed_catalog(conn, table: str, rows: list[tuple[str, str]]) -> None:
    for idx, (code, name) in enumerate(rows, start=1):
        conn.execute(
            text(
                f"INSERT INTO {table} (id, name, code) VALUES (:id, :name, :code) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": idx, "name": name, "code": code},
        )
    conn.execute(
        text(
            f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
            f"(SELECT COALESCE(MAX(id), 1) FROM {table}))"
        )
    )


def main() -> None:
    config = _alembic_config()

    if not _is_fresh_database():
        print("[bootstrap_db] Banco existente: rodando alembic upgrade head")
        command.upgrade(config, "head")
        return

    print("[bootstrap_db] Banco vazio: criando schema a partir dos models")
    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        _seed_catalog(conn, "legal_action_types", DEFAULT_TYPES)
        _seed_catalog(conn, "legal_action_statuses", DEFAULT_STATUSES)

    command.stamp(config, "head")
    print("[bootstrap_db] Schema criado e Alembic marcado como head")


if __name__ == "__main__":
    main()
