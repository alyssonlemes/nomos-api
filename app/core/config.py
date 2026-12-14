from typing import Any, Optional, Union

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    """
    Configurações da aplicação
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # API
    API_V1_PREFIX: str = "/api/v1"
    PROJECT_NAME: str = "Nomos API"
    VERSION: str = "1.0.0"
    DESCRIPTION: str = "API REST com arquitetura escalável e autenticação JWT"

    # Security
    SECRET_KEY: str = "sua-chave-secreta-super-segura-mude-isso"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 horas

    # Database (Neon em produção)
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/nomos"

    # DataJud
    DATAJUD_API_KEY: Optional[str] = None

    # Juri+ — acompanhamento de processo com aviso
    # Chave de API do painel e um segredo nosso, enviado na URL do callback.
    JURIMAI_API_TOKEN: Optional[str] = None
    JURIMAI_CALLBACK_TOKEN: Optional[str] = None
    JURIMAI_API_BASE: str = "https://jurimais.com.br/api"
    # URL pública desta API, sem barra no final. A Juri+ só aceita HTTPS.
    API_PUBLIC_URL: Optional[str] = None

    # DJEN (CNJ) — intimações pela OAB dos advogados. API pública e gratuita.
    DJEN_API_BASE: str = "https://comunicaapi.pje.jus.br"
    # Busca automática em segundo plano. Só roda com Postgres (precisa da trava do banco).
    # Proxy no Brasil para as consultas ao DJEN (ex.: http://usuario:senha@ip:8888).
    # Necessário quando a API roda fora do país; vazio = conexão direta.
    DJEN_PROXY_URL: str = ""
    DJEN_CAPTURA_ATIVA: bool = True
    DJEN_INTERVALO_HORAS: float = 4

    # Frontend publicado (ex: https://nomos-web.onrender.com)
    FRONTEND_URL: Optional[str] = None

    # CORS — JSON array ou lista separada por vírgula.
    # O Union com str impede o pydantic-settings de exigir JSON: se o valor
    # não for JSON, ele chega como texto e o validator abaixo separa por vírgula.
    BACKEND_CORS_ORIGINS: Union[list[str], str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:3002",
        "http://localhost:3003",
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:8080",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
        "http://127.0.0.1:3002",
        "http://127.0.0.1:3003",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:8080",
    ]

    # Libera previews no Render e qualquer porta local do Vite
    CORS_ALLOW_ORIGIN_REGEX: Optional[str] = (
        r"https://.*\.onrender\.com|http://(localhost|127\.0\.0\.1):\d+"
    )

    @field_validator("CORS_ALLOW_ORIGIN_REGEX", mode="before")
    @classmethod
    def empty_regex_to_none(cls, value: Any) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return [str(origin).strip().rstrip("/") for origin in value if str(origin).strip()]
        if isinstance(value, str):
            stripped = value.strip()
            if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in "'\"":
                stripped = stripped[1:-1].strip()
            if stripped.startswith("["):
                import json

                parsed = json.loads(stripped)
                return [str(origin).strip().rstrip("/") for origin in parsed if str(origin).strip()]
            return [
                origin.strip().rstrip("/")
                for origin in stripped.split(",")
                if origin.strip()
            ]
        return value

    def get_cors_origins(self) -> list[str]:
        origins = [origin.rstrip("/") for origin in self.BACKEND_CORS_ORIGINS]
        if self.FRONTEND_URL:
            frontend = self.FRONTEND_URL.strip().rstrip("/")
            if frontend and frontend not in origins:
                origins.append(frontend)
        return origins

settings = Settings()
