import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_bot_token: str
    admin_ids: set[int]
    database_path: Path
    appwrite_endpoint: str
    appwrite_project_id: str
    appwrite_database_id: str
    appwrite_api_key: str
    storage_backend: str
    convex_site_url: str
    bot_api_secret: str
    bot_admin_ids: set[int]


def _parse_ids(raw: str, variable: str) -> set[int]:
    values: set[int] = set()
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            value = int(item)
        except ValueError as exc:
            raise RuntimeError(f"{variable} contiene un ID no válido.") from exc
        if value <= 0:
            raise RuntimeError(f"{variable} solo admite IDs positivos.")
        values.add(value)
    return values


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "Falta BOT_TOKEN. Copia .env.example como .env y agrega el token de @BotFather."
        )

    admin_bot_token = os.getenv("ADMIN_BOT_TOKEN", "").strip()
    if not admin_bot_token:
        raise RuntimeError(
            "Falta ADMIN_BOT_TOKEN. Agrega el token del bot administrativo en .env."
        )

    admin_ids = _parse_ids(os.getenv("ADMIN_IDS", ""), "ADMIN_IDS")
    database_path = Path(
        os.getenv("DATABASE_PATH", str(PROJECT_ROOT / "data" / "robot_arena.db"))
    )
    storage_backend = os.getenv("STORAGE_BACKEND", "sqlite").strip().lower()
    if storage_backend not in {"sqlite", "appwrite", "convex"}:
        raise RuntimeError("STORAGE_BACKEND debe ser 'sqlite', 'appwrite' o 'convex'.")

    convex_site_url = os.getenv("CONVEX_SITE_URL", "").strip()
    bot_api_secret = os.getenv("BOT_API_SECRET", "").strip()
    bot_admin_ids = _parse_ids(os.getenv("BOT_ADMIN_IDS", ""), "BOT_ADMIN_IDS")
    if storage_backend == "convex":
        if not convex_site_url:
            raise RuntimeError("Falta CONVEX_SITE_URL para STORAGE_BACKEND=convex.")
        if not convex_site_url.startswith("https://"):
            raise RuntimeError("CONVEX_SITE_URL debe ser una URL HTTPS.")
        if not bot_api_secret:
            raise RuntimeError("Falta BOT_API_SECRET para STORAGE_BACKEND=convex.")
        if not bot_admin_ids:
            raise RuntimeError("Configura BOT_ADMIN_IDS con al menos un administrador para Convex.")

    return Settings(
        bot_token=token,
        admin_bot_token=admin_bot_token,
        admin_ids=admin_ids,
        database_path=database_path,
        appwrite_endpoint=os.getenv(
            "APPWRITE_ENDPOINT", "https://nyc.cloud.appwrite.io/v1"
        ).strip(),
        appwrite_project_id=os.getenv("APPWRITE_PROJECT_ID", "").strip(),
        appwrite_database_id=os.getenv("APPWRITE_DATABASE_ID", "gallofight_db").strip(),
        appwrite_api_key=os.getenv("APPWRITE_API_KEY", "").strip(),
        storage_backend=storage_backend,
        convex_site_url=convex_site_url,
        bot_api_secret=bot_api_secret,
        bot_admin_ids=bot_admin_ids,
    )
