import pytest

from kg.assistant.rules import find_date, translate


@pytest.mark.parametrize("text,expected", [
    ("on 2026-12-03", "2026-12-03"), ("on 3 December", "2026-12-03"), ("Dec 9th", "2026-12-09"),
    ("nothing here", None)])
def test_dates(text, expected):
    assert find_date(text) == expected


@pytest.mark.parametrize("text", ["on 31 November", "Feb 30th", "on 2026-02-30"])
def test_impossible_dates_raise(text):
    with pytest.raises(ValueError):
        find_date(text)


@pytest.mark.parametrize("q,intent,params", [
    ("Which machines are on line 2 on 2026-12-01?", "read", {"line": "L2", "day": "2026-12-01"}),
    ("Which machine has the lowest OEE?", "read", {"code": "OEE"}),
    ("Which die is installed in P-101 on 2026-12-04?", "read", {"machine": "P-101", "day": "2026-12-04"}),
    ("Where does the health of P-101 come from on 2026-12-02?", "read", {"kpi": "P-101.HEALTH", "day": "2026-12-02"}),
    ("What was the OEE of P-201 on 9 December?", "read", {"kpi": "P-201.OEE", "day": "2026-12-09"}),
    ("Move R-102 to C1B from 2026-12-14", "write", {"machine": "R-102", "cell": "C1B", "day": "2026-12-14"}),
    ("Retire sensor P-201-HYD from 2026-12-14", "write", {"sensor": "P-201-HYD", "day": "2026-12-14"}),
])
def test_translations(q, intent, params):
    t = translate(q)
    assert t is not None and t.intent == intent
    assert {k: t.params[k] for k in params} == params


def test_unsupported():
    assert translate("What is the weather in Glasgow?") is None
