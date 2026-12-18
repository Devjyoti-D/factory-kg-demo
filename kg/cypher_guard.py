"""Classify a Cypher statement before anything runs it.

    read       -> may run immediately (and still runs in a READ transaction)
    write      -> becomes a change request that waits for a person to approve it
    forbidden  -> never runs, not even after approval

This is a first line of defence, not the only one: reads run in a read-only
transaction (Neo4j refuses writes there), every query has a timeout, and an
approved write is dry-run first so the reviewer sees its effect.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

WRITE = ["CREATE", "MERGE", "DELETE", "DETACH", "SET", "REMOVE", "FOREACH"]

FORBIDDEN = {
    r"\bDROP\b": "schema or database drop",
    r"\bCREATE\s+(OR\s+REPLACE\s+)?(INDEX|CONSTRAINT|DATABASE|ALIAS|USER|ROLE)\b": "schema/admin change",
    r"\b(ALTER|GRANT|DENY|REVOKE|TERMINATE)\b": "admin command",
    r"\b(START|STOP)\s+DATABASE\b": "admin command",
    r"\bSHOW\s+(USERS?|ROLES?|PRIVILEGES|DATABASES?|TRANSACTIONS|SETTINGS)\b": "admin command",
    r"\bLOAD\s+CSV\b": "file/network access",
    r"\bUSE\s+\w": "database switch",
    r"\bCALL\s+(?!\{)[\w.`]+": "procedure call",
    r"\bIN\s+TRANSACTIONS\b": "batched transactions",
    r"\bDETACH\s+DELETE\b": "cascading delete",
}


@dataclass
class Verdict:
    kind: str                      # read | write | forbidden
    reasons: list[str] = field(default_factory=list)

    @property
    def ok_to_run_now(self) -> bool:
        return self.kind == "read"


def _strip(cypher: str) -> str:
    """Remove comments and quoted text so keywords inside strings are ignored."""
    s = re.sub(r"/\*.*?\*/", " ", cypher, flags=re.S)
    s = re.sub(r"//[^\n]*", " ", s)
    s = re.sub(r"'(?:[^'\\]|\\.)*'", "''", s)
    s = re.sub(r'"(?:[^"\\]|\\.)*"', '""', s)
    s = re.sub(r"`[^`]*`", "``", s)
    return s


def classify(cypher: str) -> Verdict:
    if not cypher or not cypher.strip():
        return Verdict("forbidden", ["empty query"])
    s = _strip(cypher)
    if ";" in s.strip().rstrip(";"):
        return Verdict("forbidden", ["multiple statements"])
    if len(cypher) > 4000:
        return Verdict("forbidden", ["query too long"])
    reasons = [why for pat, why in FORBIDDEN.items() if re.search(pat, s, flags=re.I)]
    if reasons:
        return Verdict("forbidden", sorted(set(reasons)))
    writes = [w for w in WRITE if re.search(rf"\b{w}\b", s, flags=re.I)]
    if writes:
        return Verdict("write", [f"uses {w}" for w in writes])
    if not re.search(r"\bRETURN\b", s, flags=re.I):
        return Verdict("forbidden", ["read query has no RETURN"])
    return Verdict("read")
