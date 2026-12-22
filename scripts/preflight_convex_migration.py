"""Preflight de solo lectura para preparar una migración a Convex.

No importa, corrige ni modifica datos. Los detalles cifrados nunca se imprimen.
Uso:
    python -m scripts.preflight_convex_migration --source sqlite
    python -m scripts.preflight_convex_migration --source appwrite
    python -m scripts.preflight_convex_migration --compare
    python -m scripts.preflight_convex_migration --source sqlite --report preflight.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import hashlib
import os
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

TABLES = (
    "users", "matches", "streams", "results", "audit_logs", "competitions",
    "robots", "competition_robots", "wallets", "bets", "wallet_transactions",
    "bet_commissions", "payment_methods", "deposit_requests",
    "payout_destinations", "cash_accounts", "cash_ledger", "payout_requests",
)
MAX_SAFE_INTEGER = 9_007_199_254_740_991
BUSINESS_FIELDS = {
    "users": {"telegram_id", "username", "first_name", "display_name", "is_banned", "created_at"},
    "matches": {"id", "title", "game", "scheduled_at", "status", "created_by", "created_at", "competition_id"},
    "streams": {"id", "match_id", "platform", "url", "created_by", "created_at"},
    "results": {"id", "match_id", "winner", "details", "published_by", "created_at"},
    "audit_logs": {"id", "admin_id", "action", "target_id", "details", "created_at"},
    "competitions": {"id", "name", "description", "starts_at", "ends_at", "status", "created_by", "created_at"},
    "robots": {"id", "name", "description", "owner_telegram_id", "created_at"},
    "competition_robots": {"competition_id", "robot_id", "registered_at"},
    "wallets": {"telegram_id", "balance", "depleted_at", "created_at"},
    "bets": {"id", "match_id", "user_id", "robot_side", "amount", "status", "opponent_bet_id", "created_at", "settled_at"},
    "wallet_transactions": {"id", "user_id", "amount", "kind", "details", "created_at"},
    "bet_commissions": {"id", "match_id", "bet_id", "amount", "created_at"},
    "payment_methods": {"id", "name", "kind", "currency", "instructions", "recipient_label", "recipient_details", "is_active", "created_by", "created_at"},
    "deposit_requests": {"id", "user_id", "payment_method_id", "currency", "amount_minor", "reference", "proof_file_id", "status", "reviewed_by", "review_note", "created_at", "reviewed_at"},
    "payout_destinations": {"id", "user_id", "kind", "currency", "holder_name", "details", "is_active", "created_at", "updated_at"},
    "cash_accounts": {"id", "user_id", "currency", "balance_minor", "reserved_minor", "updated_at"},
    "cash_ledger": {"id", "user_id", "currency", "amount_minor", "kind", "reference_type", "reference_id", "idempotency_key", "created_at"},
    "payout_requests": {"id", "user_id", "destination_id", "currency", "amount_minor", "destination_snapshot", "status", "requested_at", "reviewed_by", "reviewed_at", "review_note", "paid_by", "paid_at", "payment_reference"},
}
CURRENCIES = {"USD", "DOP", "CUP"}
PK_FIELDS = {
    "users": "telegram_id", "wallets": "telegram_id",
    "competition_robots": ("competition_id", "robot_id"),
}
FK_FIELDS = {
    "matches": {"competition_id": ("competitions", "id"), "robot_a_id": ("robots", "id"), "robot_b_id": ("robots", "id")},
    "streams": {"match_id": ("matches", "id")},
    "results": {"match_id": ("matches", "id"), "winner_robot_id": ("robots", "id")},
    "robots": {"owner_telegram_id": ("users", "telegram_id")},
    "competition_robots": {"competition_id": ("competitions", "id"), "robot_id": ("robots", "id")},
    "wallets": {"telegram_id": ("users", "telegram_id")},
    "bets": {"match_id": ("matches", "id"), "user_id": ("users", "telegram_id"), "opponent_bet_id": ("bets", "id")},
    "wallet_transactions": {"user_id": ("users", "telegram_id")},
    "bet_commissions": {"match_id": ("matches", "id"), "bet_id": ("bets", "id")},
    "deposit_requests": {"user_id": ("users", "telegram_id"), "payment_method_id": ("payment_methods", "id")},
    "payout_destinations": {"user_id": ("users", "telegram_id")},
    "cash_accounts": {"user_id": ("users", "telegram_id")},
    "cash_ledger": {"user_id": ("users", "telegram_id")},
    "payout_requests": {"user_id": ("users", "telegram_id"), "destination_id": ("payout_destinations", "id")},
}
INTEGER_FIELDS = {
    "users": ("telegram_id",), "matches": ("id", "created_by", "competition_id", "robot_a_id", "robot_b_id"),
    "streams": ("id", "match_id", "created_by"), "results": ("id", "match_id", "published_by", "winner_robot_id"),
    "competitions": ("id", "created_by"), "robots": ("id", "owner_telegram_id"),
    "competition_robots": ("competition_id", "robot_id"), "wallets": ("telegram_id", "balance"),
    "bets": ("id", "match_id", "user_id", "amount", "opponent_bet_id"),
    "wallet_transactions": ("id", "user_id", "amount"), "bet_commissions": ("id", "match_id", "bet_id", "amount"),
    "deposit_requests": ("id", "user_id", "payment_method_id", "amount_minor"),
    "payout_destinations": ("id", "user_id"), "cash_accounts": ("id", "user_id", "balance_minor", "reserved_minor"),
    "cash_ledger": ("id", "user_id", "amount_minor", "reference_id"),
    "payout_requests": ("id", "user_id", "destination_id", "amount_minor"),
}
MONEY_FIELDS = {
    "wallets": ("balance",), "bets": ("amount",),
    "wallet_transactions": ("amount",), "bet_commissions": ("amount",),
    "deposit_requests": ("amount_minor",), "cash_accounts": ("balance_minor", "reserved_minor"),
    "cash_ledger": ("amount_minor",), "payout_requests": ("amount_minor",),
}


def _key(row: dict[str, Any], field: str | tuple[str, ...]) -> Any:
    return tuple(row.get(part) for part in field) if isinstance(field, tuple) else row.get(field)


def _integer_or_zero(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0

def normalize_appwrite_rows(
    table: str, rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Convierte IDs numéricos y recupera claves de metadatos TablesDB."""
    normalized: list[dict[str, Any]] = []
    integer_fields = set(INTEGER_FIELDS.get(table, ()))
    for original in rows:
        row = dict(original)
        row_id = row.get("_row_id")
        for field in integer_fields:
            value = row.get(field)
            if isinstance(value, str) and value.strip().lstrip("-").isdigit():
                row[field] = int(value.strip())
        if table in {"users", "wallets"} and row.get("telegram_id") is None:
            if isinstance(row_id, str) and row_id.lstrip("-").isdigit():
                row["telegram_id"] = int(row_id)
        elif table == "competition_robots":
            if row.get("competition_id") is None or row.get("robot_id") is None:
                if isinstance(row_id, str) and "_" in row_id:
                    left, right = row_id.split("_", 1)
                    if left.lstrip("-").isdigit() and right.lstrip("-").isdigit():
                        row.setdefault("competition_id", int(left))
                        row.setdefault("robot_id", int(right))
        elif table not in {"users", "wallets"} and row.get("id") is None:
            if isinstance(row_id, str) and row_id.lstrip("-").isdigit():
                row["id"] = int(row_id)
        normalized.append(row)
    return normalized


def validate_data(data: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Devuelve un informe sin incluir valores de campos sensibles."""
    issues: list[dict[str, Any]] = []
    counts = {table: len(data.get(table, [])) for table in TABLES}
    indexes: dict[str, dict[str, set[Any]]] = {}
    for table in TABLES:
        rows = data.get(table, [])
        pk = PK_FIELDS.get(table, "id")
        keys = [_key(row, pk) for row in rows]
        missing_keys = sum(
            any(value is None for value in key) if isinstance(key, tuple) else key is None
            for key in keys
        )
        if missing_keys:
            issues.append({"code": "missing_primary_key", "table": table, "count": missing_keys})
        duplicates = [value for value, n in Counter(keys).items() if n > 1]
        if duplicates:
            issues.append({"code": "duplicate_primary_key", "table": table, "count": len(duplicates)})
        indexes[table] = {}
        for field in {pk} if isinstance(pk, str) else set(pk):
            indexes[table][field] = {row.get(field) for row in rows}
        if isinstance(pk, tuple):
            indexes[table]["__composite__"] = set(keys)

    for table, rows in data.items():
        for row in rows:
            for field in INTEGER_FIELDS.get(table, ()):
                value = row.get(field)
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(value, int):
                    issues.append({"code": "invalid_integer", "table": table, "field": field})
                elif field in MONEY_FIELDS.get(table, ()) and abs(value) > MAX_SAFE_INTEGER:
                    issues.append({"code": "unsafe_money_integer", "table": table, "field": field})
            currency = row.get("currency")
            if currency is not None and currency not in CURRENCIES:
                issues.append({"code": "invalid_currency", "table": table})
            for field, (parent, parent_field) in FK_FIELDS.get(table, {}).items():
                value = row.get(field)
                if value is not None and value not in indexes.get(parent, {}).get(parent_field, set()):
                    issues.append({"code": "orphan_reference", "table": table, "field": field, "parent": parent})

    for table, fields in (("cash_accounts", ("user_id", "currency")), ("cash_ledger", ("idempotency_key",))):
        seen = Counter(tuple(row.get(f) for f in fields) for row in data.get(table, []))
        for value, n in seen.items():
            if n > 1:
                issues.append({"code": "duplicate_unique_key", "table": table, "fields": list(fields), "count": n})

    for table, rows in data.items():
        for row in rows:
            if table in {"deposit_requests", "payout_requests"} and isinstance(row.get("amount_minor"), int) and not isinstance(row.get("amount_minor"), bool) and row["amount_minor"] <= 0:
                issues.append({"code": "non_positive_amount", "table": table})
            if table == "wallets" and isinstance(row.get("balance"), int) and not isinstance(row.get("balance"), bool) and row["balance"] < 0:
                issues.append({"code": "negative_wallet_balance", "table": table})
            if table == "bets" and isinstance(row.get("amount"), int) and not isinstance(row.get("amount"), bool) and (row["amount"] < 10 or row["amount"] % 10 != 0):
                issues.append({"code": "invalid_bet_amount", "table": table})
            if table == "cash_ledger" and row.get("amount_minor") == 0:
                issues.append({"code": "zero_ledger_movement", "table": table})

    # Reconcilia snapshots contra movimientos. No se muestran IDs ni importes.
    ledgers: dict[tuple[Any, Any], list[dict[str, Any]]] = defaultdict(list)
    for row in data.get("cash_ledger", []):
        ledgers[(row.get("user_id"), row.get("currency"))].append(row)
    for account in data.get("cash_accounts", []):
        entries = ledgers[(account.get("user_id"), account.get("currency"))]
        balance = sum(_integer_or_zero(x.get("amount_minor")) for x in entries if x.get("kind") in {"deposit_credit", "payout_paid"})
        reserved = sum(
            -_integer_or_zero(x.get("amount_minor")) if x.get("kind") == "payout_reserve"
            else -_integer_or_zero(x.get("amount_minor")) if x.get("kind") == "payout_release"
            else _integer_or_zero(x.get("amount_minor")) if x.get("kind") == "payout_paid"
            else 0 for x in entries
        )
        if balance != account.get("balance_minor") or reserved != account.get("reserved_minor"):
            issues.append({"code": "cash_ledger_mismatch", "table": "cash_accounts"})
        if not isinstance(account.get("balance_minor"), int) or not isinstance(account.get("reserved_minor"), int):
            issues.append({"code": "invalid_cash_account", "table": "cash_accounts"})
        elif not (0 <= account["reserved_minor"] <= account["balance_minor"] <= MAX_SAFE_INTEGER):
            issues.append({"code": "invalid_cash_account", "table": "cash_accounts"})

    account_keys = {(row.get("user_id"), row.get("currency")) for row in data.get("cash_accounts", [])}
    for ledger in data.get("cash_ledger", []):
        if (ledger.get("user_id"), ledger.get("currency")) not in account_keys:
            issues.append({"code": "cash_ledger_without_account", "table": "cash_ledger"})

    deposit_refs = Counter(
        (row.get("payment_method_id"), row.get("currency"), row.get("reference"))
        for row in data.get("deposit_requests", []) if row.get("reference")
    )
    for _, count in deposit_refs.items():
        if count > 1:
            issues.append({"code": "duplicate_deposit_reference", "table": "deposit_requests", "count": count})

    ledger_by_reference = Counter(
        (r.get("reference_type"), r.get("reference_id"), r.get("kind"))
        for r in data.get("cash_ledger", [])
    )
    for request in data.get("deposit_requests", []):
        credits = ledger_by_reference[("deposit", request.get("id"), "deposit_credit")]
        if request.get("status") == "verified" and credits != 1:
            issues.append({"code": "deposit_credit_count_mismatch", "table": "deposit_requests"})
        if request.get("status") != "verified" and credits:
            issues.append({"code": "unexpected_deposit_credit", "table": "deposit_requests"})
    for request in data.get("payout_requests", []):
        ref = ("payout", request.get("id"))
        reserves = ledger_by_reference[(ref[0], ref[1], "payout_reserve")]
        releases = ledger_by_reference[(ref[0], ref[1], "payout_release")]
        paid = ledger_by_reference[(ref[0], ref[1], "payout_paid")]
        expected = {
            "pending_review": (1, 0, 0), "approved": (1, 0, 0),
            "rejected": (1, 1, 0), "paid": (1, 0, 1),
        }.get(request.get("status"))
        if expected is not None and (reserves, releases, paid) != expected:
            issues.append({"code": "payout_ledger_state_mismatch", "table": "payout_requests"})

    return {
        "source": "unknown",
        "status": "PASS" if not issues else "FAIL",
        "tables": counts,
        "total_rows": sum(counts.values()),
        "issue_count": len(issues),
        "issues": issues,
        "read_only": True,
    }


def read_sqlite(path: Path) -> tuple[sqlite3.Connection, dict[str, list[dict[str, Any]]]]:
    if not path.is_file():
        raise FileNotFoundError(f"No se encontró SQLite: {path}")
    connection = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        connection.close()
        raise RuntimeError(f"SQLite integrity_check: {integrity}")
    existing = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = sorted(set(TABLES) - existing)
    if missing:
        connection.close()
        raise RuntimeError("Faltan tablas SQLite: " + ", ".join(missing))
    data = {
        table: [dict(row) for row in connection.execute(f'SELECT * FROM "{table}"')]
        for table in TABLES
    }
    fk_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        data["__sqlite_fk_errors__"] = [{"table": str(row[0])} for row in fk_errors]
    return connection, data


async def read_appwrite_store(store: Any) -> dict[str, list[dict[str, Any]]]:
    """Lee todas las tablas por list_rows; no expone métodos de escritura."""
    from bot.appwrite_database import _dict

    data = {}
    for table in TABLES:
        raw_rows = [_dict(row) for row in await store.list_rows(table, limit=500)]
        data[table] = normalize_appwrite_rows(table, raw_rows)
    return data


async def read_appwrite() -> dict[str, list[dict[str, Any]]]:
    load_dotenv()
    from appwrite.client import Client
    from appwrite.services.tables_db import TablesDB
    from bot.appwrite_store import AppwriteStore

    values = {
        "APPWRITE_ENDPOINT": os.getenv("APPWRITE_ENDPOINT", "https://nyc.cloud.appwrite.io/v1").strip(),
        "APPWRITE_PROJECT_ID": os.getenv("APPWRITE_PROJECT_ID", "").strip(),
        "APPWRITE_DATABASE_ID": os.getenv("APPWRITE_DATABASE_ID", "gallofight_db").strip(),
        "APPWRITE_API_KEY": os.getenv("APPWRITE_API_KEY", "").strip(),
    }
    missing = [key for key, value in values.items() if not value]
    if missing:
        raise RuntimeError("Faltan variables de Appwrite: " + ", ".join(missing) + ". No compartas la API Key.")
    client = Client().set_endpoint(values["APPWRITE_ENDPOINT"]).set_project(values["APPWRITE_PROJECT_ID"]).set_key(values["APPWRITE_API_KEY"])
    store = AppwriteStore(TablesDB(client), values["APPWRITE_DATABASE_ID"])
    return await read_appwrite_store(store)



def _canonical_value(table: str, field: str, value: Any) -> Any:
    if field in {"is_banned", "is_active"} and value in (0, 1, False, True):
        return bool(value)
    return value


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]


def compare_snapshots(sqlite_data, appwrite_data, sample_limit: int = 10) -> dict[str, Any]:
    """Compara claves y contenido sin imprimir datos de negocio."""
    table_reports = {}
    any_difference = False
    for table in TABLES:
        pk = PK_FIELDS.get(table, "id")

        def index_rows(rows):
            indexed = {}
            duplicates = 0
            for row in rows:
                key = _key(row, pk)
                encoded_key = json.dumps(key, ensure_ascii=False, sort_keys=True, default=str)
                if encoded_key in indexed:
                    duplicates += 1
                    continue
                indexed[encoded_key] = {
                    field: _canonical_value(table, field, row.get(field))
                    for field in BUSINESS_FIELDS[table]
                    if row.get(field) is not None
                }
            return indexed, duplicates

        left, left_duplicates = index_rows(sqlite_data.get(table, []))
        right, right_duplicates = index_rows(appwrite_data.get(table, []))
        left_keys, right_keys = set(left), set(right)
        only_sqlite = sorted(left_keys - right_keys)
        only_appwrite = sorted(right_keys - left_keys)
        changed = []
        changed_fields = Counter()
        for key in sorted(left_keys & right_keys):
            fields = set(left[key]) | set(right[key])
            differing = [field for field in fields if left[key].get(field) != right[key].get(field)]
            if differing:
                changed.append(key)
                changed_fields.update(differing)
        has_difference = bool(only_sqlite or only_appwrite or changed or left_duplicates or right_duplicates)
        any_difference = any_difference or has_difference
        table_reports[table] = {
            "sqlite_rows": len(sqlite_data.get(table, [])),
            "appwrite_rows": len(appwrite_data.get(table, [])),
            "missing_in_appwrite": len(only_sqlite),
            "missing_in_sqlite": len(only_appwrite),
            "changed_records": len(changed),
            "changed_fields": dict(sorted(changed_fields.items())),
            "duplicate_keys_sqlite": left_duplicates,
            "duplicate_keys_appwrite": right_duplicates,
            "samples": {
                "missing_in_appwrite": [_fingerprint(key) for key in only_sqlite[:sample_limit]],
                "missing_in_sqlite": [_fingerprint(key) for key in only_appwrite[:sample_limit]],
                "changed_records": [_fingerprint(key) for key in changed[:sample_limit]],
            },
        }
    return {
        "comparison": "sqlite_vs_appwrite",
        "status": "FAIL" if any_difference else "PASS",
        "tables": table_reports,
        "read_only": True,
        "sensitive_values_included": False,
        "sample_ids_are_sha256_prefixes": True,
    }


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Preflight Convex de solo lectura")
    parser.add_argument("--source", choices=("sqlite", "appwrite"), help="Ejecutar preflight individual")
    parser.add_argument("--compare", action="store_true", help="Comparar SQLite y Appwrite sin modificar fuentes")
    parser.add_argument("--database", type=Path, default=Path(os.getenv("DATABASE_PATH", "data/robot_arena.db")))
    parser.add_argument("--report", type=Path, help="Ruta opcional para guardar el informe JSON")
    args = parser.parse_args()
    if not args.compare and not args.source:
        parser.error("indica --source sqlite|appwrite o --compare")
    if args.compare and args.source:
        parser.error("--compare no se combina con --source")
    connection = None
    sqlite_connection = None
    try:
        if args.compare:
            sqlite_connection, sqlite_data = read_sqlite(args.database)
            fk_count = len(sqlite_data.pop("__sqlite_fk_errors__", []))
            appwrite_data = asyncio.run(read_appwrite())
            report = compare_snapshots(sqlite_data, appwrite_data)
            if fk_count:
                report["sqlite_foreign_key_errors"] = fk_count
                report["status"] = "FAIL"
        else:
            if args.source == "sqlite":
                connection, data = read_sqlite(args.database)
                fk_count = len(data.pop("__sqlite_fk_errors__", []))
            else:
                data = asyncio.run(read_appwrite())
                fk_count = 0
            report = validate_data(data)
            report["source"] = args.source
            if fk_count:
                report["issues"].append({"code": "sqlite_foreign_key_check_failed", "count": fk_count})
                report["issue_count"] += 1
                report["status"] = "FAIL"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if report["status"] != "PASS":
            raise SystemExit(2)
    finally:
        if connection is not None:
            connection.close()
        if sqlite_connection is not None:
            sqlite_connection.close()


if __name__ == "__main__":
    main()
