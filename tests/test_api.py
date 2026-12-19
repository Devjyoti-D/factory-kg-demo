"""End-to-end tests against a real Neo4j (they reset the database)."""
import pytest

pytestmark = pytest.mark.neo4j


def test_health_and_lines(client):
    assert client.get("/health").json()["neo4j"] is True
    assert [l["id"] for l in client.get("/lines").json()] == ["L1", "L2"]


def test_assets_respect_validity_dates(client):
    def machines(day):
        cells = client.get(f"/lines/L2/assets?as_of={day}").json()["cells"]
        return {m["id"] for c in cells for m in c["machines"]}
    assert "R-102" not in machines("2026-12-02")      # moved to line 2 on 3 Dec
    assert "R-102" in machines("2026-12-03")
    assert client.get("/lines/L9/assets").status_code == 404


def test_die_change_changes_lineage(client):
    def die_sensor(day):
        nodes = client.get(f"/kpis/P-101.HEALTH/lineage?as_of={day}").json()["nodes"]
        return [n["id"] for n in nodes if n["id"].startswith("P-101-DIE_TEMP")]
    assert die_sensor("2026-12-05") == ["P-101-DIE_TEMP-1"]
    assert die_sensor("2026-12-06") == ["P-101-DIE_TEMP-2"]


def test_value_provenance_reaches_raw_layer(client):
    p = client.get("/values/P-201.OEE@2026-12-09/provenance").json()
    assert p["layer"] == 3 and p["runs"][0]["id"] == "RUN-KPI-2026-12-09"
    clean = p["cleaned"][0]
    assert clean["id"] == "CLEAN-P-201-2026-12-09" and clean["die_temp_imputed"] > 0
    sensors = {r["sensor"] for r in clean["raw"]}
    assert {"P-201-FORCE", "P-201-DIE_TEMP", "P-201-STATE"} <= sensors
    assert all(len(r["sha256"]) == 64 for r in clean["raw"])


def test_ids_are_case_insensitive(client):
    assert client.get("/values/p-201.oee@2026-12-09/provenance").status_code == 200
    assert client.get("/kpis/p-201.oee/lineage").status_code == 200


def test_kpi_values_are_ordered_and_filtered(client):
    v = client.get("/kpis/P-201.OEE/values").json()
    days = [x["period_start"] for x in v]
    assert len(days) == 14 and days == sorted(days)
    assert all(x["runs"] for x in v)
    week2 = client.get("/kpis/P-201.OEE/values?start=2026-12-07&end=2026-12-13").json()
    assert len(week2) == 7
    assert client.get("/kpis/NOPE.OEE/values").status_code == 404


def test_data_quality_is_clean(client):
    q = client.get("/data-quality").json()
    for key in ("kpi_values_without_clean_data", "kpi_values_without_run", "clean_without_raw",
                "raw_without_sensor", "layer_violations", "inverted_intervals", "overlapping_parents"):
        assert q[key] == 0, key
    assert q["cleaning_totals"]["spikes_repaired"] > 0


def test_assistant_read(client):
    r = client.post("/assistant/ask", json={"question": "Which die is installed in P-101 on 2026-12-04?"}).json()
    assert r["status"] == "answered" and r["rows"][0]["die"] == "DIE-A17"


def test_impossible_date_is_an_error_not_a_crash(client):
    r = client.post("/assistant/ask", json={"question": "What was the OEE of P-201 on 31 November?"})
    assert r.status_code == 200 and r.json()["status"] == "error"


def test_change_waits_for_approval_then_applies(client):
    r = client.post("/assistant/ask", json={"question": "Move R-201 to C1B from 2026-12-14",
                                            "user": "operator"}).json()
    assert r["status"] == "pending_approval" and r["impact"]["relationships_created"] == 1
    cr = r["change_request"]
    # nothing changed yet
    hist = client.get("/machines/R-201/history").json()
    assert len(hist) == 1
    assert client.post(f"/change-requests/{cr}/approve", json={"reviewer": "operator"}).status_code == 403
    ok = client.post(f"/change-requests/{cr}/approve", json={"reviewer": "dd"})
    assert ok.status_code == 200 and ok.json()["status"] == "applied"
    hist = client.get("/machines/R-201/history").json()
    assert [h["parent"] for h in hist] == ["C2B", "C1B"] and hist[0]["valid_to"] == "2026-12-14"
    assert client.post(f"/change-requests/{cr}/approve", json={"reviewer": "dd"}).status_code == 409


def test_reject(client):
    r = client.post("/assistant/ask", json={"question": "Retire sensor P-101-HYD from 2026-12-14"}).json()
    out = client.post(f"/change-requests/{r['change_request']}/reject", json={"reviewer": "dd", "note": "no"})
    assert out.json()["status"] == "rejected"
    hist = client.get("/sensors/P-101-HYD/history").json()
    assert hist[0]["valid_to"] is None                 # unchanged


@pytest.mark.parametrize("reviewer", ["operator", "Operator", " operator "])
def test_cannot_review_own_request(client, reviewer):
    r = client.post("/assistant/ask", json={"question": "Retire sensor P-101-HYD from 2026-12-14",
                                            "user": "operator"}).json()
    out = client.post(f"/change-requests/{r['change_request']}/reject", json={"reviewer": reviewer})
    assert out.status_code == 403


def test_change_that_matches_nothing_is_not_queued(client):
    before = len(client.get("/change-requests").json())
    r = client.post("/assistant/ask", json={"question": "Retire sensor P-999-HYD from 2026-12-14"}).json()
    assert r["status"] == "blocked"
    assert len(client.get("/change-requests").json()) == before


@pytest.mark.parametrize("day", ["2026-12-01", "2026-12-03"])
def test_backdated_move_is_refused(client, day):
    """R-102 joined its current cell on 3 December, so it can't leave on or before that day."""
    r = client.post("/assistant/ask", json={"question": f"Move R-102 to C1B from {day}"}).json()
    assert r["status"] == "error" and "start" in r["message"]
    assert client.get("/data-quality").json()["inverted_intervals"] == 0


def test_approval_rechecks_dates(client):
    """Two moves queued together: applying the later one makes the earlier one invalid."""
    def propose(day, cell):
        return client.post("/assistant/ask", json={"question": f"Move R-101 to {cell} from {day}"}).json()["change_request"]
    first, second = propose("2026-12-14", "C1B"), propose("2026-12-20", "C1C")
    assert client.post(f"/change-requests/{second}/approve", json={"reviewer": "dd"}).status_code == 200
    assert client.post(f"/change-requests/{first}/approve", json={"reviewer": "dd"}).status_code == 400
    assert client.get(f"/change-requests/{first}").json()["status"] == "failed"
    assert client.get("/data-quality").json()["inverted_intervals"] == 0


class FakeLLM:
    """Stands in for the language model so we can test what happens when it misbehaves."""
    def __init__(self, cypher, intent="read"):
        self.cypher, self.intent, self.model = cypher, intent, "fake"

    def translate(self, q):
        from kg.assistant.types import Translation
        return Translation(cypher=self.cypher, intent=self.intent, translator="llm:fake")


def test_destructive_llm_output_is_blocked(graph):
    from kg.assistant.service import Assistant
    a = Assistant(graph, mode="llm", llm=FakeLLM("MATCH (n) DETACH DELETE n"))
    assert a.ask("delete everything")["status"] == "blocked"
    assert graph.read("MATCH (n:Machine) RETURN count(n) AS c")[0]["c"] == 10


def test_write_mislabelled_as_read_still_needs_approval(graph):
    from kg.assistant.service import Assistant
    a = Assistant(graph, mode="llm", llm=FakeLLM(
        "MATCH (m:Machine {id: 'P-101'}) SET m.name = 'hacked' RETURN m.name AS name", intent="read"))
    r = a.ask("what is P-101 called?")
    assert r["status"] == "pending_approval"
    assert graph.read("MATCH (m:Machine {id: 'P-101'}) RETURN m.name AS n")[0]["n"] != "hacked"
