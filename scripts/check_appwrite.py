"""Comprueba la conexión y las 18 tablas de Appwrite sin modificar datos.

Ejecutar desde la raíz:
    python -m scripts.check_appwrite

Solo necesita el permiso rows.read; no enumera ni modifica el esquema.
"""
from __future__ import annotations

from appwrite.exception import AppwriteException
from appwrite.query import Query

from bot.appwrite_client import create_appwrite_tables
from bot.config import load_settings


EXPECTED_TABLES = (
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
    "payment_methods",
    "deposit_requests",
    "payout_destinations",
    "cash_accounts",
    "cash_ledger",
    "payout_requests",
)


def main() -> None:
    settings = load_settings()
    tables_db = create_appwrite_tables(settings)

    print("Conectando con Appwrite...")
    print(f"Base de datos: {settings.appwrite_database_id}")

    failures: list[str] = []
    for table_id in EXPECTED_TABLES:
        try:
            response = tables_db.list_rows(
                database_id=settings.appwrite_database_id,
                table_id=table_id,
                queries=[Query.limit(1)],
            )
            total = getattr(response, "total", None)
            count_text = f"{total} registros" if total is not None else "accesible"
            print(f"  [OK] {table_id}: {count_text}")
        except AppwriteException as error:
            print(
                f"  [ERROR] {table_id}: código {error.code} "
                f"({error.type}): {error.message}"
            )
            failures.append(table_id)

    if failures:
        print("\nNo se pudo verificar: " + ", ".join(failures))
        raise SystemExit(1)

    print(f"\n[OK] Conexión correcta y las {len(EXPECTED_TABLES)} tablas están accesibles.")
    print("Comprobación de solo lectura: no modifica Appwrite ni SQLite.")


if __name__ == "__main__":
    main()
