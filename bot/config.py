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

    raw_admins = os.getenv("ADMIN_IDS", "")
    admin_ids: set[int] = set()
    for item in raw_admins.split(","):
        item = item.strip()
        if item:
            try:
                admin_ids.add(int(item))
            except ValueError as exc:
                raise RuntimeError(f"ADMIN_IDS contiene un ID no válido: {item}") from exc

    database_path = Path(
        os.getenv("DATABASE_PATH", str(PROJECT_ROOT / "data" / "robot_arena.db"))
    )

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
        storage_backend=os.getenv("STORAGE_BACKEND", "sqlite").strip().lower(),
    )
