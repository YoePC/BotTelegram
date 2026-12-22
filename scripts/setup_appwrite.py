""""Crea en Appwrite TablesDB el esquema inicial de GalloFight.

Ejecutar desde la raíz del repositorio:
    python -m scripts.setup_appwrite

El script es idempotente: conserva tablas/columnas existentes y solo crea las faltantes.
No migra datos ni modifica SQLite.
"""
from __future__ import annotations

import os
import time

from appwrite.client import Client
from appwrite.exception import AppwriteException
from appwrite.services.tables_db import TablesDB
from dotenv import load_dotenv


load_dotenv()

ENDPOINT = os.getenv("APPWRITE_ENDPOINT", "").strip()
PROJECT_ID = os.getenv("APPWRITE_PROJECT_ID", "").strip()
API_KEY = os.getenv("APPWRITE_SETUP_API_KEY", "").strip()
DATABASE_ID = os.getenv("APPWRITE_DATABASE_ID", "gallofight_db").strip()

# (column key, Appwrite type, required, varchar size)
SCHEMA: dict[str, list[tuple[str, str, bool, int | None]]] = {
    "users": [
        ("telegram_id", "bigint", True, None),
        ("username", "varchar", False, 100),
        ("first_name", "varchar", True, 255),
        ("display_name", "varchar", False, 64),
        ("is_banned", "boolean", False, None),
        ("created_at", "varchar", False, 32),
    ],
    "matches": [
        ("id", "bigint", True, None),
        ("title", "varchar", True, 255),
        ("game", "varchar", True, 120),
        ("scheduled_at", "varchar", True, 64),
        ("status", "varchar", True, 32),
        ("created_by", "bigint", True, None),
        ("created_at", "varchar", False, 32),
        ("competition_id", "bigint", False, None),
        ("robot_a_id", "bigint", False, None),
        ("robot_b_id", "bigint", False, None),
    ],
    "streams": [
        ("id", "bigint", True, None),
        ("match_id", "bigint", True, None),
        ("platform", "varchar", True, 80),
        ("url", "varchar", True, 2048),
        ("created_by", "bigint", True, None),
        ("created_at", "varchar", False, 32),
    ],
    "results": [
        ("id", "bigint", True, None),
        ("match_id", "bigint", True, None),
        ("winner", "varchar", True, 255),
        ("details", "text", True, None),
        ("published_by", "bigint", True, None),
        ("created_at", "varchar", False, 32),
        ("winner_robot_id", "bigint", False, None),
    ],
    "audit_logs": [
        ("id", "bigint", True, None),
        ("admin_id", "bigint", True, None),
        ("action", "varchar", True, 120),
        ("target_id", "bigint", False, None),
        ("details", "text", True, None),
        ("created_at", "varchar", False, 32),
    ],
    "competitions": [
        ("id", "bigint", True, None),
        ("name", "varchar", True, 255),
        ("description", "text", True, None),
        ("starts_at", "varchar", True, 64),
        ("ends_at", "varchar", True, 64),
        ("status", "varchar", True, 32),
        ("created_by", "bigint", True, None),
        ("created_at", "varchar", False, 32),
    ],
    "robots": [
        ("id", "bigint", True, None),
        ("name", "varchar", True, 255),
        ("description", "text", True, None),
        ("owner_telegram_id", "bigint", True, None),
        ("created_at", "varchar", False, 32),
    ],
    "competition_robots": [
        ("competition_id", "bigint", True, None),
        ("robot_id", "bigint", True, None),
        ("registered_at", "varchar", False, 32),
    ],
    "wallets": [
        ("telegram_id", "bigint", True, None),
        ("balance", "integer", True, None),
        ("depleted_at", "varchar", False, 32),
        ("created_at", "varchar", False, 32),
    ],
    "bets": [
        ("id", "bigint", True, None),
        ("match_id", "bigint", True, None),
        ("user_id", "bigint", True, None),
        ("robot_side", "varchar", True, 1),
        ("amount", "integer", True, None),
        ("status", "varchar", True, 32),
        ("opponent_bet_id", "bigint", False, None),
        ("created_at", "varchar", False, 32),
        ("settled_at", "varchar", False, 32),
    ],
    "wallet_transactions": [
        ("id", "bigint", True, None),
        ("user_id", "bigint", False, None),
        ("amount", "integer", True, None),
        ("kind", "varchar", True, 80),
        ("details", "text", True, None),
        ("created_at", "varchar", False, 32),
    ],
    "bet_commissions": [
        ("id", "bigint", True, None),
        ("match_id", "bigint", True, None),
        ("bet_id", "bigint", True, None),
        ("amount", "integer", True, None),
        ("created_at", "varchar", False, 32),
    ],
    "payment_methods": [
        ("id", "bigint", True, None), ("name", "varchar", True, 100),
        ("kind", "varchar", True, 40), ("currency", "varchar", True, 3),
        ("instructions", "text", True, None), ("recipient_label", "varchar", False, 120),
        ("recipient_details", "text", False, None), ("is_active", "boolean", True, None),
        ("created_by", "bigint", True, None), ("created_at", "varchar", False, 32),
    ],
    "deposit_requests": [
        ("id", "bigint", True, None), ("user_id", "bigint", True, None),
        ("payment_method_id", "bigint", True, None), ("currency", "varchar", True, 3),
        ("amount_minor", "bigint", True, None), ("reference", "varchar", False, 160),
        ("proof_file_id", "varchar", False, 255), ("status", "varchar", True, 32),
        ("reviewed_by", "bigint", False, None), ("review_note", "text", False, None),
        ("created_at", "varchar", False, 32), ("reviewed_at", "varchar", False, 32),
    ],
    "payout_destinations": [
        ("id", "bigint", True, None), ("user_id", "bigint", True, None),
        ("kind", "varchar", True, 32), ("currency", "varchar", True, 3),
        ("holder_name", "varchar", True, 100), ("details", "varchar", True, 4096),
        ("is_active", "boolean", True, None), ("created_at", "varchar", True, 40),
        ("updated_at", "varchar", True, 40),
    ],
    "cash_accounts": [
        ("id", "bigint", True, None), ("user_id", "bigint", True, None),
        ("currency", "varchar", True, 3), ("balance_minor", "bigint", True, None),
        ("reserved_minor", "bigint", True, None), ("updated_at", "varchar", True, 40),
    ],
    "cash_ledger": [
        ("id", "bigint", True, None), ("user_id", "bigint", True, None),
        ("currency", "varchar", True, 3), ("amount_minor", "bigint", True, None),
        ("kind", "varchar", True, 40), ("reference_type", "varchar", True, 32),
        ("reference_id", "bigint", True, None), ("idempotency_key", "varchar", True, 120),
        ("created_at", "varchar", True, 40),
    ],
    "payout_requests": [
        ("id", "bigint", True, None), ("user_id", "bigint", True, None),
        ("destination_id", "bigint", True, None), ("currency", "varchar", True, 3),
        ("amount_minor", "bigint", True, None), ("destination_snapshot", "varchar", True, 8192),
        ("status", "varchar", True, 24), ("requested_at", "varchar", True, 40),
        ("reviewed_by", "bigint", False, None), ("reviewed_at", "varchar", False, 40),
        ("review_note", "varchar", True, 1000), ("paid_by", "bigint", False, None),
        ("paid_at", "varchar", False, 40), ("payment_reference", "varchar", True, 200),
    ],

}


# Índices para los filtros más frecuentes del backend. Appwrite los procesa
# de forma asíncrona; crear un índice existente produce conflicto (409).
INDEXES: dict[str, list[tuple[str, list[str], str]]] = {
    "robots": [("owner_telegram_id_idx", ["owner_telegram_id"], "key")],
    "competition_robots": [("competition_id_idx", ["competition_id"], "key")],
    "bets": [
        ("match_id_idx", ["match_id"], "key"),
        ("user_id_idx", ["user_id"], "key"),
    ],
    "payout_destinations": [
        ("id_unique", ["id"], "unique"),
        ("user_id_idx", ["user_id"], "key"),
        ("is_active_idx", ["is_active"], "key"),
    ],
    "cash_accounts": [
        ("id_unique", ["id"], "unique"),
        ("user_currency_unique", ["user_id", "currency"], "unique"),
        ("user_id_idx", ["user_id"], "key"),
        ("currency_idx", ["currency"], "key"),
    ],
    "cash_ledger": [
        ("id_unique", ["id"], "unique"),
        ("idempotency_key_unique", ["idempotency_key"], "unique"),
        ("user_currency_idx", ["user_id", "currency"], "key"),
    ],
    "payout_requests": [
        ("id_unique", ["id"], "unique"),
        ("user_id_idx", ["user_id"], "key"),
        ("status_idx", ["status"], "key"),
        ("destination_id_idx", ["destination_id"], "key"),
    ],
}


def create_index_if_missing(service: TablesDB, table_id: str, key: str, columns: list[str], index_type: str = "key") -> None:
    try:
        service.create_index(
            database_id=DATABASE_ID,
            table_id=table_id,
            key=key,
            type=index_type,
            columns=columns,
        )
        print(f"    [OK] Índice creado: {key}")
    except AppwriteException as error:
        if not is_conflict(error):
            raise
        print(f"    [EXISTE/PROCESANDO] Índice: {key}")


def is_conflict(error: AppwriteException) -> bool:
    return getattr(error, "code", None) == 409


def create_table_if_missing(service: TablesDB, table_id: str) -> None:
    try:
        service.create_table(
            database_id=DATABASE_ID,
            table_id=table_id,
            name=table_id.replace("_", " ").title(),
        )
        print(f"[OK] Tabla creada: {table_id}")
    except AppwriteException as error:
        if not is_conflict(error):
            raise
        print(f"[EXISTE] Tabla: {table_id}")


def create_column_if_missing(
    service: TablesDB,
    table_id: str,
    key: str,
    kind: str,
    required: bool,
    size: int | None,
) -> None:
    # El SDK Python usa "big_int" (dos palabras) para el método BigInt.
    method_name = {
        "bigint": "create_big_int_column",
        "integer": "create_integer_column",
        "varchar": "create_varchar_column",
        "text": "create_text_column",
        "boolean": "create_boolean_column",
    }[kind]
    method = getattr(service, method_name)
    arguments = {
        "database_id": DATABASE_ID,
        "table_id": table_id,
        "key": key,
        "required": required,
    }
    if size is not None:
        arguments["size"] = size

    try:
        method(**arguments)
        print(f"    [OK] Columna: {key}")
        # Appwrite procesa la creación de columnas de forma asíncrona.
        time.sleep(0.4)
    except AppwriteException as error:
        if not is_conflict(error):
            raise
        print(f"    [EXISTE] Columna: {key}")


def main() -> None:
    missing = [
        name for name, value in {
            "APPWRITE_ENDPOINT": ENDPOINT,
            "APPWRITE_PROJECT_ID": PROJECT_ID,
            "APPWRITE_SETUP_API_KEY": API_KEY,
        }.items() if not value
    ]
    if missing:
        raise SystemExit(
            "Faltan variables en .env: " + ", ".join(missing)
            + ". La clave de configuración solo debe usarse para preparar el esquema; no la publiques."
        )

    client = Client()
    client.set_endpoint(ENDPOINT)
    client.set_project(PROJECT_ID)
    client.set_key(API_KEY)
    service = TablesDB(client)

    print(f"Preparando esquema en Appwrite Database: {DATABASE_ID}")
    for table_id, columns in SCHEMA.items():
        create_table_if_missing(service, table_id)
        for key, kind, required, size in columns:
            create_column_if_missing(
                service, table_id, key, kind, required, size
            )
        for index_key, index_columns, index_type in INDEXES.get(table_id, []):
            create_index_if_missing(service, table_id, index_key, index_columns, index_type)

    print("\nEsquema inicial preparado.")
    print("Nota: este paso NO migra datos ni cambia el almacenamiento del bot.")


if __name__ == "__main__":
    main()
