import os
import re
from dotenv import load_dotenv
from pathlib import Path
from typing import List

BASE_DIR = Path(__file__).resolve().parent
env_path = BASE_DIR / 'env'
if env_path.exists():
    load_dotenv(env_path)
    print(f" Загружен env файл: {env_path}")
else:
    print(f" env файл не найден: {env_path}")
    load_dotenv()


def jwt_ttl_minutes(value: str) -> int:
    match = re.fullmatch(r"([1-9][0-9]{0,3})(m|h|d)", value)
    if not match:
        raise ValueError("JWT_EXPIRES_IN must use minutes, hours, or days, up to 24h")
    duration = int(match[1]) * {"m": 1, "h": 60, "d": 1440}[match[2]]
    if duration > 1440:
        raise ValueError("JWT_EXPIRES_IN cannot exceed 24h")
    return duration


class Config:
    # База данных
    DB_NAME = os.getenv("DB_NAME", "nba")
    DB_USER = os.getenv("DB_USER", "postgres")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")
    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "5432")

    # Redis настройки
    REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", None)
    REDIS_DB = int(os.getenv("REDIS_DB", 0))

    @property
    def DATABASE_URL(self) -> str:
        # Приоритет 1: готовая строка подключения из окружения (Render, Neon)
        url_from_env = os.getenv("DATABASE_URL")
        if url_from_env:
            return url_from_env

        # Приоритет 2: сборка из отдельных переменных (локальная разработка)
        if all([self.DB_NAME, self.DB_USER, self.DB_PASSWORD]):
            return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

        return ""

    # JWT настройки
    # Единый источник секрета: берётся только из окружения, без fallback.
    # Fail-closed: если секрет не задан, приложение не запускается.
    JWT_SECRET = os.getenv("JWT_SECRET")
    if not JWT_SECRET:
        raise ValueError("JWT_SECRET must be set in the environment (see .env.example)!")

    JWT_EXPIRES_IN = os.getenv("JWT_EXPIRES_IN") or (
        "1h" if os.getenv("ENVIRONMENT") == "production" else "1d"
    )
    JWT_TTL_MINUTES = jwt_ttl_minutes(JWT_EXPIRES_IN)
    RUN_SCHEDULER = os.getenv("SCORE_RUN_SCHEDULER", "1") == "1"

    # Пути
    BASE_DIR = Path(__file__).resolve().parent
    MODEL_DIR = os.getenv("MODEL_DIR", str(BASE_DIR / "models"))
    DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "nba.sqlite"))

    # Настройки нейросети
    STATS = ['pts', 'reb', 'ast', 'stl', 'blk', 'tov', 'pf', 'fg_pct', 'fg3_pct', 'ft_pct']

    # Окружение
    ENVIRONMENT = os.getenv("ENVIRONMENT", "development")

    @property
    def ALLOWED_ORIGINS(self) -> List[str]:
        # Источник один — переменная окружения (список через запятую). Без wildcard.
        raw = os.getenv("ALLOWED_ORIGINS")
        if raw:
            origins = [o.strip() for o in raw.split(",") if o.strip()]
            if "*" in origins:
                raise ValueError("ALLOWED_ORIGINS must list explicit origins")
            return origins
        if self.ENVIRONMENT == "production":
            # В production origins задаются явно; отсутствие списка — пустой allowlist.
            return []
        return [
            "http://localhost:3000",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
        ]

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT == "development"

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"


config = Config()

if config.is_production:
    if not os.getenv("DATABASE_URL") and not all(os.getenv(key) for key in ("DB_HOST", "DB_USER", "DB_NAME", "DB_PASSWORD")):
        raise ValueError("Set DATABASE_URL or explicit PostgreSQL connection settings in production")
    if config.JWT_SECRET == "change-me-to-a-long-random-secret":
        raise ValueError("Replace the example JWT secret before running in production")
