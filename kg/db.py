"""Thin wrapper around the official Neo4j Python driver.

Two rules are enforced here rather than trusted to callers:
  * read() runs in a READ transaction, so Neo4j itself refuses any write;
  * every query has a timeout, so a runaway query cannot hang the API.
"""
from __future__ import annotations

from typing import Any

from neo4j import GraphDatabase, READ_ACCESS, WRITE_ACCESS, unit_of_work

from .config import settings


class Graph:
    def __init__(self, uri: str | None = None, user: str | None = None,
                 password: str | None = None, database: str | None = None):
        self.driver = GraphDatabase.driver(
            uri or settings.neo4j_uri,
            auth=(user or settings.neo4j_user, password or settings.neo4j_password),
            notifications_min_severity="OFF",
        )
        self.database = database or settings.neo4j_database

    def close(self) -> None:
        self.driver.close()

    def ping(self) -> bool:
        try:
            self.driver.verify_connectivity()
            return True
        except Exception:
            return False

    def _run(self, mode: str, cypher: str, params: dict[str, Any] | None,
             limit: int | None) -> list[dict[str, Any]]:
        with self.driver.session(database=self.database, default_access_mode=mode) as s:
            @unit_of_work(timeout=settings.query_timeout_s)
            def work(tx):
                result = tx.run(cypher, params or {})
                rows = []
                for record in result:
                    rows.append(record.data())
                    if limit is not None and len(rows) >= limit:
                        break
                return rows
            runner = s.execute_read if mode == READ_ACCESS else s.execute_write
            return runner(work)

    def read(self, cypher: str, params: dict[str, Any] | None = None,
             limit: int | None = None) -> list[dict[str, Any]]:
        return self._run(READ_ACCESS, cypher, params, limit)

    def write(self, cypher: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self._run(WRITE_ACCESS, cypher, params, None)

    def write_summary(self, cypher: str, params: dict[str, Any] | None = None) -> dict[str, int]:
        """Run a write and return Neo4j's counters (nodes created, properties set, ...)."""
        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as s:
            @unit_of_work(timeout=settings.query_timeout_s)
            def work(tx):
                summary = tx.run(cypher, params or {}).consume()
                c = summary.counters
                return {k: getattr(c, k) for k in (
                    "nodes_created", "nodes_deleted", "relationships_created",
                    "relationships_deleted", "properties_set", "labels_added")}
            return s.execute_write(work)

    # ---- used by the human-approval workflow ------------------------------
    _COUNTERS = ("nodes_created", "nodes_deleted", "relationships_created",
                 "relationships_deleted", "properties_set", "labels_added", "labels_removed")

    def dry_run(self, cypher: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run a write inside a transaction, record what it WOULD change, then roll back."""
        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as s:
            tx = s.begin_transaction(timeout=settings.query_timeout_s)
            try:
                result = tx.run(cypher, params or {})
                rows = [r.data() for r in result]
                c = result.consume().counters
                return {"rows": rows[:20], **{k: getattr(c, k) for k in self._COUNTERS}}
            finally:
                tx.rollback()

    def write_atomic(self, statements: list[tuple[str, dict[str, Any]]]) -> list[list[dict]]:
        """Run several statements in ONE transaction: all succeed or none do."""
        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as s:
            @unit_of_work(timeout=settings.query_timeout_s)
            def work(tx):
                return [[r.data() for r in tx.run(c, p)] for c, p in statements]
            return s.execute_write(work)
