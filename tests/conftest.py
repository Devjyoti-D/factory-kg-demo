"""Shared fixtures. Tests marked `neo4j` need a running database and RESET it."""
import pytest

from kg.db import Graph


@pytest.fixture(scope="session")
def graph():
    g = Graph()
    if not g.ping():
        pytest.skip("Neo4j is not reachable (set NEO4J_URI / NEO4J_PASSWORD)")
    from kg.seed import load
    from ml.publish_to_graph import publish
    load(g, wipe=True)
    publish(g)
    yield g
    g.close()


@pytest.fixture()
def client(graph, monkeypatch):
    monkeypatch.setenv("ASSISTANT_MODE", "rules")
    from fastapi.testclient import TestClient
    from kg import api
    from kg.assistant.service import Assistant
    with TestClient(api.app) as c:
        api.app.state.assistant = Assistant(api.app.state.graph, mode="rules")
        yield c
