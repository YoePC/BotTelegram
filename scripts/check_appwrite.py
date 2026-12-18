"""Comprueba la conexión y el esquema de Appwrite sin modificar datos.

Ejecutar desde la raíz:
    python -m scripts.check_appwrite
"""
from __future__ import annotations

from appwrite.exception import AppwriteException

from bot.appwrite_client import create_appwrite_tables
from bot.config import load_settings


EXPECTED_TABLES = {
    "users",
    "matches",
    "streams",
    "results",
    "audit_logs",
    "competitions",
    "robots",
    "competition_robots",
    "wallets",
    "bets",
    "wallet_transactions",
    "bet_commissions",
}


def main() -> None:
    settings = load_settings()
    tables_db = create_appwrite_tables(settings)

    print("Conectando con Appwrite...")
    try:
        response = tables_db.list_tables(database_id=settings.appwrite_database_id)
    except AppwriteException as error:
        print(
            f"[ERROR] Appwrite respondió con código {error.code} "
            f"({error.type}): {error.message}"
        )
        raise SystemExit(1) from error

    tables = getattr(response, "tables", None)
    if tables is None:
        payload = response.to_dict() if hasattr(response, "to_dict") else response
        tables = payload.get("tables", []) if isinstance(payload, dict) else []

    found: set[str] = set()
    for table in tables:
        if isinstance(table, dict):
            table_id = table.get("id") or table.get("$id")
        else:
            table_id = getattr(table, "id", None)
        if table_id:
            found.add(str(table_id))

    print(f"[OK] Conexión establecida con la base: {settings.appwrite_database_id}")
    print(f"Tablas encontradas: {len(found)}")
    for table_id in sorted(found):
        print(f"  [OK] {table_id}")

    missing = EXPECTED_TABLES - found
    if missing:
        print("\n[AVISO] No se encontraron estas tablas:")
        for table_id in sorted(missing):
            print(f"  - {table_id}")
        raise SystemExit(1)

    print("\n[OK] Las 12 tablas esperadas están disponibles.")
    print("Esta comprobación es de solo lectura; no modifica Appwrite ni SQLite.")


if __name__ == "__main__":
    main()
