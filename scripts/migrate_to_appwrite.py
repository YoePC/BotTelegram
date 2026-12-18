"""Importa SQLite a Appwrite TablesDB sin modificar el archivo de origen.

Primero ejecutar en modo simulación:
    python -m scripts.migrate_to_appwrite

Solo cuando la simulación sea correcta, ejecutar:
    python -m scripts.migrate_to_appwrite --apply

La importación conserva los IDs SQLite en columnas y usa IDs deterministas
de fila Appwrite, por lo que puede reanudarse sin duplicar registros.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path
from typing import Any

from appwrite.client import Client
from appwrite.exception import AppwriteException
from appwrite.services.tables_db import TablesDB
from dotenv import load_dotenv


load_dotenv()
ENDPOINT = os.getenv("APPWRITE_ENDPOINT", "").strip()
PROJECT_ID = os.getenv("APPWRITE_PROJECT_ID", "").strip()
API_KEY = os.getenv("APPWRITE_API_KEY", "").strip()
DATABASE_ID = os.getenv("APPWRITE_DATABASE_ID", "gallofight_db").strip()
SQLITE_PATH = Path(os.getenv("DATABASE_PATH", "data/robot_arena.db"))

# Orden de inserción: primero las tablas padre y después sus dependientes.
TABLES = (
    "users",
    "competitions",
    "matches",
    "robots",
    "streams",
    "results",
    "audit_logs",
    "competition_robots",
    "wallets",
    "bets",
    "wallet_transactions",
    "bet_commissions",
)


def row_id_for(table: str, row: dict[str, Any]) -> str:
    if table in ("users", "wallets"):
        return str(row["telegram_id"])
    if table == "competition_robots":
        return f'{row["competition_id"]}_{row["robot_id"]}'
    return str(row["id"])


def read_source(path: Path) -> tuple[sqlite3.Connection, dict[str, list[dict[str, Any]]]]:
    if not path.is_file():
        raise SystemExit(f"No se encontró la base SQLite: {path}")

    connection = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        connection.close()
        raise SystemExit(f"SQLite no pasó la comprobación de integridad: {integrity}")

    data: dict[str, list[dict[str, Any]]] = {}
    for table in TABLES:
        rows = connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
        data[table] = [dict(row) for row in rows]
    return connection, data


def validate_local_data(data: dict[str, list[dict[str, Any]]]) -> None:
    # Verifica que cada ID de fila Appwrite sea válido y no se repita.
    for table, rows in data.items():
        ids = [row_id_for(table, row) for row in rows]
        if len(ids) != len(set(ids)):
            raise SystemExit(f"Hay IDs de fila duplicados en SQLite: {table}")
        invalid = [value for value in ids if not value or len(value) > 36]
        if invalid:
            raise SystemExit(f"Hay IDs incompatibles con Appwrite en {table}: {invalid[:3]}")


def create_appwrite_client() -> TablesDB:
    missing = [
        key for key, value in {
            "APPWRITE_ENDPOINT": ENDPOINT,
            "APPWRITE_PROJECT_ID": PROJECT_ID,
            "APPWRITE_API_KEY": API_KEY,
        }.items() if not value
    ]
    if missing:
        raise SystemExit(
            "Faltan variables en .env: " + ", ".join(missing)
            + ". No compartas la API Key."
        )
    client = Client()
    client.set_endpoint(ENDPOINT)
    client.set_project(PROJECT_ID)
    client.set_key(API_KEY)
    return TablesDB(client)


def import_rows(service: TablesDB, data: dict[str, list[dict[str, Any]]]) -> None:
    for table in TABLES:
        rows = data[table]
        created = 0
        existing = 0
        for row in rows:
            appwrite_id = row_id_for(table, row)
            try:
                service.get_row(
                    database_id=DATABASE_ID,
                    table_id=table,
                    row_id=appwrite_id,
                )
                existing += 1
                continue
            except AppwriteException as error:
                if getattr(error, "code", None) != 404:
                    raise

            try:
                service.create_row(
                    database_id=DATABASE_ID,
                    table_id=table,
                    row_id=appwrite_id,
                    data=row,
                )
                created += 1
            except AppwriteException as error:
                # Un 409 puede ocurrir si la fila apareció entre get_row y create_row.
                if getattr(error, "code", None) == 409:
                    existing += 1
                else:
                    raise
        print(f"[OK] {table}: {created} creados, {existing} ya existentes, {len(rows)} origen")


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrar SQLite a Appwrite TablesDB")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Confirma la escritura de filas en Appwrite. Sin esta opción solo simula.",
    )
    args = parser.parse_args()

    connection, data = read_source(SQLITE_PATH)
    try:
        validate_local_data(data)
        print(f"SQLite verificado: {SQLITE_PATH}")
        total = 0
        for table in TABLES:
            count = len(data[table])
            total += count
            print(f"  {table}: {count}")
        print(f"Total de registros: {total}")

        if not args.apply:
            print("\nSIMULACIÓN: no se ha escrito nada en Appwrite.")
            print("Si los conteos son correctos, ejecuta con --apply para importar.")
            return

        service = create_appwrite_client()
        print(f"\nImportando a Appwrite Database: {DATABASE_ID}")
        import_rows(service, data)
        print("\nImportación terminada. SQLite no fue modificado.")
        print("Ejecuta nuevamente sin cambios para comprobar que no duplica filas.")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
