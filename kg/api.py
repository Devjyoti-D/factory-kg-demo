"""REST API for the factory knowledge graph.

    uvicorn kg.api:app --reload        then open http://localhost:8000  (UI)
                                        or http://localhost:8000/docs (OpenAPI)
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .assistant.service import Assistant, ReviewError
from .db import Graph
from .repository import Repository

TODAY = date(2026, 12, 13)          # last day of the synthetic data
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.graph = Graph()
    yield
    app.state.graph.close()


app = FastAPI(
    title="Factory knowledge graph (personal demo, synthetic data)",
    version="1.0.0",
    description="Asset hierarchy, KPI lineage and an LLM assistant whose changes need human "
                "approval. All factory data is fictional; Line 3 replays the public Tennessee "
                "Eastman benchmark.",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def graph() -> Graph:
    return app.state.graph


def repo(g: Graph = Depends(graph)) -> Repository:
    return Repository(g)


def assistant(g: Graph = Depends(graph)) -> Assistant:
    if getattr(app.state, "assistant", None) is None:
        app.state.assistant = Assistant(g)
    return app.state.assistant


AsOf = Query(None, description="Date (YYYY-MM-DD) to evaluate validity intervals on. Default: 2026-12-13")


def _found(x, what: str):
    if x is None:
        raise HTTPException(404, f"{what} not found")
    return x


# ------------------------------------------------------------------- system
@app.get("/", include_in_schema=False)
def ui():
    return FileResponse(STATIC / "index.html")


@app.get("/health", tags=["system"])
def health(g: Graph = Depends(graph)):
    return {"status": "ok" if g.ping() else "degraded", "neo4j": g.ping()}


@app.get("/stats", tags=["system"])
def stats(r: Repository = Depends(repo)):
    return r.counts()


@app.get("/data-quality", tags=["system"])
def data_quality(r: Repository = Depends(repo)):
    return r.data_quality()


# ------------------------------------------------------------------- assets
@app.get("/lines", tags=["assets"])
def lines(r: Repository = Depends(repo)):
    return r.lines()


@app.get("/lines/{line_id}/assets", tags=["assets"],
         summary="List the cells, machines and sensors on a line, as of a date")
def line_assets(line_id: str, as_of: date | None = AsOf, r: Repository = Depends(repo)):
    return _found(r.line_assets(line_id.upper(), as_of or TODAY), "Line")


@app.get("/machines/{machine_id}", tags=["assets"])
def machine(machine_id: str, as_of: date | None = AsOf, r: Repository = Depends(repo)):
    return _found(r.machine(machine_id.upper(), as_of or TODAY), "Machine")


@app.get("/machines/{machine_id}/history", tags=["assets"], summary="Which cell a machine belonged to, over time")
def machine_history(machine_id: str, r: Repository = Depends(repo)):
    return _found(r.asset_history(machine_id.upper()) or None, "Machine")


@app.get("/sensors/{sensor_id}/history", tags=["assets"])
def sensor_history(sensor_id: str, r: Repository = Depends(repo)):
    return _found(r.sensor_history(sensor_id.upper()) or None, "Sensor")


# --------------------------------------------------------------------- KPIs
@app.get("/kpis", tags=["kpis"])
def kpis(asset: str | None = None, code: str | None = None, r: Repository = Depends(repo)):
    return r.kpis(asset.upper() if asset else None, code.upper() if code else None)


@app.get("/kpis/{kpi_id}/lineage", tags=["kpis"],
         summary="Show the lineage of a KPI: inputs, assets, source systems and latest value provenance")
def kpi_lineage(kpi_id: str, as_of: date | None = AsOf, r: Repository = Depends(repo)):
    return _found(r.kpi_lineage(kpi_id.upper(), as_of or TODAY), "KPI")


@app.get("/kpis/{kpi_id}/values", tags=["kpis"])
def kpi_values(kpi_id: str, start: date | None = None, end: date | None = None,
               r: Repository = Depends(repo)):
    values = r.kpi_values(kpi_id.upper(), start, end)
    if not values and not r.kpis_exist(kpi_id.upper()):
        raise HTTPException(404, "KPI not found")
    return values


@app.get("/values/{value_id}/provenance", tags=["kpis"],
         summary="Where a single KPI value came from: datasets, checksums, source systems, run")
def value_provenance(value_id: str, r: Repository = Depends(repo)):
    return _found(r.value_provenance(value_id.upper()), "KPI value")


# ---------------------------------------------------------------- assistant
class Ask(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    user: str = Field("operator", max_length=80)


class Review(BaseModel):
    reviewer: str = Field(min_length=1, max_length=80)
    note: str = Field("", max_length=500)


@app.get("/assistant/info", tags=["assistant"])
def assistant_info(a: Assistant = Depends(assistant)):
    t = a._translator()
    return {"mode": a.mode, "translator": "rules (offline)" if t is None else f"llm:{t.model}"}


@app.post("/assistant/ask", tags=["assistant"],
          summary="Ask in plain English. Reads run immediately; changes wait for approval.")
def ask(body: Ask, a: Assistant = Depends(assistant)):
    return a.ask(body.question, body.user)


@app.get("/change-requests", tags=["assistant"])
def change_requests(status: str | None = Query(None, pattern="^(pending|applied|rejected|failed)$"),
                    a: Assistant = Depends(assistant)):
    return a.list_requests(status)


@app.get("/change-requests/{cr_id}", tags=["assistant"])
def change_request(cr_id: str, a: Assistant = Depends(assistant)):
    return _found(a.get_request(cr_id), "Change request")


@app.post("/change-requests/{cr_id}/approve", tags=["assistant"])
def approve(cr_id: str, body: Review, a: Assistant = Depends(assistant)):
    try:
        return a.approve(cr_id, body.reviewer, body.note)
    except ReviewError as e:
        raise HTTPException(e.status, str(e))


@app.post("/change-requests/{cr_id}/reject", tags=["assistant"])
def reject(cr_id: str, body: Review, a: Assistant = Depends(assistant)):
    try:
        return a.reject(cr_id, body.reviewer, body.note)
    except ReviewError as e:
        raise HTTPException(e.status, str(e))
