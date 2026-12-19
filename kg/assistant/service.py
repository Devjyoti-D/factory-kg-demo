"""Ask a question -> Cypher -> (read: run now) | (write: wait for a human).

Lifecycle of a change the assistant proposes:

    pending --approve--> applied        (the write and the status change commit together)
            --approve--> failed         (the write raised an error; nothing changed)
            --reject---> rejected

Every ChangeRequest is stored in the graph itself, so the audit trail (who
asked, what the model wrote, what the dry run said it would change, who
approved it and when) is queryable like any other data.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from ..config import settings
from ..cypher_guard import classify
from ..db import Graph
from . import rules
from .types import Translation

MAX_IMPACT = 25   # a single approved change may not touch more than this many nodes/relationships


class ReviewError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Assistant:
    def __init__(self, graph: Graph, mode: str | None = None, llm=None):
        self.g = graph
        self.mode = mode or settings.assistant_mode
        self._llm = llm

    # ------------------------------------------------------------- translate
    def _translator(self):
        if self.mode == "rules":
            return None
        if self._llm is None:
            from .llm import LLMTranslator, credentials_available
            if self.mode == "auto" and not credentials_available():
                return None
            self._llm = LLMTranslator()
        return self._llm

    def translate(self, question: str) -> Translation | None:
        llm = self._translator()
        if llm is not None:
            return llm.translate(question)
        t = rules.translate(question)
        if t is not None:
            t.translator = "rules"
        return t

    # ------------------------------------------------------------------- ask
    def ask(self, question: str, user: str = "anonymous") -> dict[str, Any]:
        started = time.perf_counter()
        try:
            t = self.translate(question)
        except ValueError as e:         # e.g. "31 November"
            return {"status": "error", "question": question, "message": f"Invalid date: {e}."}
        if t is None or t.intent == "unsupported" or not t.cypher:
            return {"status": "unsupported", "question": question,
                    "message": (t.explanation if t else None) or
                    "I couldn't turn that into a query. Try asking about lines, cells, machines, "
                    "sensors, KPIs or lineage."}
        verdict = classify(t.cypher)
        base = {"question": question, "cypher": t.cypher, "params": t.params,
                "explanation": t.explanation, "translator": t.translator,
                "classified_as": verdict.kind, "reasons": verdict.reasons}
        if verdict.kind == "forbidden":
            return {**base, "status": "blocked",
                    "message": "This query is not allowed: " + ", ".join(verdict.reasons)}
        if verdict.kind == "read":
            try:
                rows = self.g.read(t.cypher, t.params, limit=settings.max_rows)
            except Exception as e:
                return {**base, "status": "error", "message": _short(e)}
            return {**base, "status": "answered", "rows": _jsonable(rows),
                    "row_count": len(rows), "ms": round((time.perf_counter() - started) * 1000, 1)}

        # write: dry-run it, then park it for a human
        try:
            impact = self.g.dry_run(t.cypher, t.params)
        except Exception as e:
            return {**base, "status": "error", "message": "Dry run failed: " + _short(e)}
        touched = sum(v for k, v in impact.items() if k != "rows" and isinstance(v, int)
                      and k != "properties_set")
        if touched > MAX_IMPACT:
            return {**base, "status": "blocked",
                    "message": f"Proposed change would touch {touched} items (limit {MAX_IMPACT})."}
        impact_summary = {k: v for k, v in impact.items() if k != "rows" and v}
        if not impact_summary:
            return {**base, "status": "blocked",
                    "message": "Nothing in the graph matches this change. Check the ids."}
        cr_id = "CR-" + uuid.uuid4().hex[:8].upper()
        self.g.write("""
            CREATE (c:ChangeRequest {id: $id, status: 'pending', question: $q, cypher: $cypher,
                    params: $params, explanation: $expl, translator: $tr, impact: $impact,
                    proposed_by: $user, proposed_at: datetime()})""",
                     {"id": cr_id, "q": question, "cypher": t.cypher, "params": json.dumps(t.params),
                      "expl": t.explanation, "tr": t.translator,
                      "impact": json.dumps(impact_summary), "user": user})
        return {**base, "status": "pending_approval", "change_request": cr_id,
                "impact": impact_summary, "preview": _jsonable(impact["rows"]),
                "message": "This change has NOT been applied. A reviewer must approve it."}

    # ---------------------------------------------------------------- review
    def list_requests(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = self.g.read("""
            MATCH (c:ChangeRequest) WHERE $status IS NULL OR c.status = $status
            RETURN c {.*, proposed_at: toString(c.proposed_at),
                      reviewed_at: toString(c.reviewed_at)} AS c
            ORDER BY c.proposed_at DESC LIMIT 100""", {"status": status})
        return [_decode(r["c"]) for r in rows]

    def get_request(self, cr_id: str) -> dict[str, Any] | None:
        rows = self.g.read("MATCH (c:ChangeRequest {id: $id}) RETURN c {.*, "
                           "proposed_at: toString(c.proposed_at), reviewed_at: toString(c.reviewed_at)} AS c",
                           {"id": cr_id})
        return _decode(rows[0]["c"]) if rows else None

    def approve(self, cr_id: str, reviewer: str, note: str = "") -> dict[str, Any]:
        cr = self._pending(cr_id, reviewer)
        verdict = classify(cr["cypher"])        # re-check: never trust what was stored
        if verdict.kind != "write":
            raise ReviewError(422, f"Stored query no longer classifies as a write ({verdict.kind}).")
        now = datetime.now(timezone.utc)
        try:
            results = self.g.write_atomic([
                (cr["cypher"], cr["params"]),
                ("""MATCH (c:ChangeRequest {id: $id}) WHERE c.status = 'pending'
                    SET c.status = 'applied', c.reviewed_by = $who, c.review_note = $note,
                        c.reviewed_at = $now RETURN c.id AS id""",
                 {"id": cr_id, "who": reviewer, "note": note, "now": now}),
            ])
            if not results[1]:
                raise ReviewError(409, "Request was reviewed by someone else first.")
        except ReviewError:
            raise
        except Exception as e:
            self.g.write("""MATCH (c:ChangeRequest {id: $id}) SET c.status = 'failed',
                            c.reviewed_by = $who, c.reviewed_at = $now, c.error = $err""",
                         {"id": cr_id, "who": reviewer, "now": now, "err": _short(e)})
            raise ReviewError(400, "The change failed and was not applied: " + _short(e))
        return {**self.get_request(cr_id), "result": _jsonable(results[0])}

    def reject(self, cr_id: str, reviewer: str, note: str = "") -> dict[str, Any]:
        self._pending(cr_id, reviewer)
        self.g.write("""MATCH (c:ChangeRequest {id: $id}) WHERE c.status = 'pending'
                        SET c.status = 'rejected', c.reviewed_by = $who, c.review_note = $note,
                            c.reviewed_at = datetime()""", {"id": cr_id, "who": reviewer, "note": note})
        return self.get_request(cr_id)

    def _pending(self, cr_id: str, reviewer: str) -> dict[str, Any]:
        if not reviewer or not reviewer.strip():
            raise ReviewError(400, "A reviewer name is required.")
        cr = self.get_request(cr_id)
        if cr is None:
            raise ReviewError(404, f"No change request {cr_id}.")
        if cr["status"] != "pending":
            raise ReviewError(409, f"{cr_id} is already {cr['status']}.")
        if _same_person(cr.get("proposed_by"), reviewer):
            raise ReviewError(403, "You cannot approve or reject your own request.")
        return cr


def _same_person(a: str | None, b: str | None) -> bool:
    return (a or "").strip().casefold() == (b or "").strip().casefold()


def _decode(c: dict[str, Any]) -> dict[str, Any]:
    for key in ("params", "impact"):
        if isinstance(c.get(key), str):
            c[key] = json.loads(c[key])
    return c


def _jsonable(rows):
    def conv(v):
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [conv(x) for x in v]
        if hasattr(v, "iso_format"):
            return v.iso_format()
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return v
    return conv(rows)


def _short(e: Exception) -> str:
    msg = getattr(e, "message", None) or str(e)
    return msg.splitlines()[0][:300]
