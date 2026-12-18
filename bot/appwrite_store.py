"""Acceso asíncrono y transaccional a Appwrite TablesDB.

Esta capa es la base del backend Appwrite. No reemplaza todavía a Database:
el bot seguirá usando SQLite hasta completar la migración de todos sus métodos
de dominio y las pruebas de equivalencia.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable, TypeVar

from appwrite.exception import AppwriteException
from appwrite.query import Query
from appwrite.services.tables_db import TablesDB

T = TypeVar("T")


class AppwriteStore:
    """Operaciones TablesDB no bloqueantes para el event loop de aiogram."""

    def __init__(self, service: TablesDB, database_id: str):
        if not database_id:
            raise ValueError("database_id no puede estar vacío")
        self.service = service
        self.database_id = database_id

    async def _call(self, operation: Callable[..., T], **kwargs: Any) -> T:
        """Ejecuta el SDK síncrono fuera del event loop."""
        return await asyncio.to_thread(operation, **kwargs)

    async def get_row(
        self, table_id: str, row_id: str, *, transaction_id: str | None = None
    ) -> Any | None:
        arguments: dict[str, Any] = {
            "database_id": self.database_id,
            "table_id": table_id,
            "row_id": row_id,
        }
        if transaction_id:
            arguments["transaction_id"] = transaction_id
        try:
            return await self._call(self.service.get_row, **arguments)
        except AppwriteException as error:
            if getattr(error, "code", None) == 404:
                return None
            raise

    async def list_rows(
        self,
        table_id: str,
        *,
        queries: list[str] | None = None,
        limit: int = 100,
        transaction_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Obtiene todas las páginas, sin asumir que una tabla cabe en 100 filas."""
        if not 1 <= limit <= 5000:
            raise ValueError("limit debe estar entre 1 y 5000")
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page_queries = list(queries or [])
            page_queries.extend([Query.limit(limit), Query.offset(offset)])
            arguments: dict[str, Any] = {
                "database_id": self.database_id,
                "table_id": table_id,
                "queries": page_queries,
            }
            if transaction_id:
                arguments["transaction_id"] = transaction_id
            response = await self._call(self.service.list_rows, **arguments)
            page = list(response.rows)
            rows.extend(page)
            if len(page) < limit or len(rows) >= response.total:
                return rows
            offset += len(page)

    async def create_row(
        self,
        table_id: str,
        row_id: str,
        data: dict[str, Any],
        *,
        transaction_id: str | None = None,
    ) -> Any:
        arguments: dict[str, Any] = {
            "database_id": self.database_id,
            "table_id": table_id,
            "row_id": row_id,
            "data": data,
        }
        if transaction_id:
            arguments["transaction_id"] = transaction_id
        return await self._call(self.service.create_row, **arguments)

    async def update_row(
        self,
        table_id: str,
        row_id: str,
        data: dict[str, Any],
        *,
        transaction_id: str | None = None,
    ) -> Any:
        arguments: dict[str, Any] = {
            "database_id": self.database_id,
            "table_id": table_id,
            "row_id": row_id,
            "data": data,
        }
        if transaction_id:
            arguments["transaction_id"] = transaction_id
        return await self._call(self.service.update_row, **arguments)

    async def delete_row(
        self, table_id: str, row_id: str, *, transaction_id: str | None = None
    ) -> Any:
        arguments: dict[str, Any] = {
            "database_id": self.database_id,
            "table_id": table_id,
            "row_id": row_id,
        }
        if transaction_id:
            arguments["transaction_id"] = transaction_id
        return await self._call(self.service.delete_row, **arguments)

    @asynccontextmanager
    async def transaction(self, *, ttl: int = 60) -> AsyncIterator[str]:
        """Confirma todas las escrituras al salir o revierte si ocurre un error."""
        if not 5 <= ttl <= 3600:
            raise ValueError("ttl debe estar entre 5 y 3600 segundos")
        transaction = await self._call(self.service.create_transaction, ttl=ttl)
        transaction_id = transaction.id
        try:
            yield transaction_id
        except BaseException:
            await self._call(
                self.service.update_transaction,
                transaction_id=transaction_id,
                rollback=True,
            )
            raise
        else:
            result = await self._call(
                self.service.update_transaction,
                transaction_id=transaction_id,
                commit=True,
            )
            if result.status != "committed":
                raise RuntimeError(
                    f"Appwrite no confirmó el commit: {result.status}"
                )
