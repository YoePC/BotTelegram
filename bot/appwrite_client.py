"""Configuración centralizada del cliente servidor de Appwrite.

Este módulo solo prepara el cliente y TablesDB. No cambia todavía el
almacenamiento utilizado por los bots, que continúa siendo SQLite.
"""
from appwrite.client import Client
from appwrite.services.tables_db import TablesDB

from bot.config import Settings


def create_appwrite_tables(settings: Settings) -> TablesDB:
    """Crea un cliente TablesDB validando que las credenciales estén completas."""
    missing = [
        name
        for name, value in {
            "APPWRITE_ENDPOINT": settings.appwrite_endpoint,
            "APPWRITE_PROJECT_ID": settings.appwrite_project_id,
            "APPWRITE_DATABASE_ID": settings.appwrite_database_id,
            "APPWRITE_API_KEY": settings.appwrite_api_key,
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Faltan variables de Appwrite en .env: " + ", ".join(missing)
            + ". No compartas la API Key ni la publiques en GitHub."
        )

    client = Client()
    client.set_endpoint(settings.appwrite_endpoint)
    client.set_project(settings.appwrite_project_id)
    client.set_key(settings.appwrite_api_key)
    return TablesDB(client)
