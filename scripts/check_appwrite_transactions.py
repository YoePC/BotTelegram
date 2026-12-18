"""Prueba una transacción de Appwrite y la revierte sin dejar filas permanentes.

Ejecutar desde la raíz:
    python -m scripts.check_appwrite_transactions

La prueba crea temporalmente una fila dentro de una transacción y luego hace
rollback. No cambia los datos permanentes de GalloFight.
"""
from __future__ import annotations

import time
from uuid import uuid4

from appwrite.exception import AppwriteException

from bot.appwrite_client import create_appwrite_tables
from bot.config import load_settings


def main() -> None:
    settings = load_settings()
    tables_db = create_appwrite_tables(settings)

    print("Comprobando transacciones de Appwrite...")
    transaction = tables_db.create_transaction()
    transaction_id = transaction.id
    print(f"  [OK] Transacción iniciada: {transaction_id}")

    try:
        tables_db.create_row(
            database_id=settings.appwrite_database_id,
            table_id="audit_logs",
            row_id="tx" + uuid4().hex,
            data={
                "id": time.time_ns() % 9_000_000_000_000_000_000,
                "admin_id": 0,
                "action": "appwrite_transaction_check",
                "target_id": None,
                "details": "Prueba temporal; debe revertirse.",
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
            },
            transaction_id=transaction_id,
        )
        print("  [OK] Operación de escritura preparada dentro de la transacción.")

        result = tables_db.update_transaction(
            transaction_id=transaction_id,
            rollback=True,
        )
        if result.status != "rolled_back":
            raise RuntimeError(
                f"Appwrite no confirmó el rollback. Estado: {result.status}"
            )
        print("  [OK] Rollback confirmado; la fila temporal no quedó guardada.")
    except Exception:
        # Si algo falla después de abrir la transacción, intentar revertirla.
        try:
            tables_db.update_transaction(
                transaction_id=transaction_id,
                rollback=True,
            )
        except AppwriteException:
            pass
        raise

    print("\n[OK] Appwrite permite preparar y revertir operaciones transaccionales.")
    print("No se modificaron los registros permanentes de GalloFight.")


if __name__ == "__main__":
    main()
