import json
from datetime import date

from backend import storage
from backend.brief.facts import build_facts
from tests.brief.conftest import prev_thyao

D = date(2026, 12, 1)
DAYS = [date(2026, 11, 27), date(2026, 11, 30), D]
WL = [{"symbol": "THYAO.IS", "market": "bist"}]
SETTINGS = {"BRIEF_TIME": "18:30", "EVDS_API_KEY": None}


def test_build_facts_assembles_and_filters_seen(fake_deps):
    storage.mark_seen("kap", ["kap:1"], "2026-11-28")
    f = build_facts(D, WL, SETTINGS, fake_deps, DAYS)
    assert [k["id"] for k in f["kap"]] == ["kap:2"]
    assert f["stocks"][0]["symbol"] == "THYAO.IS" and isinstance(f["stocks"][0]["events"], list)
    assert "score" not in json.dumps(f)
    assert f["date"] == "2026-12-01" and f["prev_date"] is None
    assert f["themes"] and all(set(t) == {"theme", "ret_1d"} for t in f["themes"])


def test_build_facts_uses_previous_brief_for_events(fake_deps_with):
    storage.save_brief("2026-11-30", "ok", "rules", None, "", {"stocks": [prev_thyao(rsi14=68.0)]}, [])
    f = build_facts(D, WL, SETTINGS, fake_deps_with(rsi14=72.0), DAYS)
    assert "rsi_cross_70_up" in [e["kind"] for e in f["stocks"][0]["events"]]
    assert f["prev_date"] == "2026-11-30" and f["skipped_days"] == []


def test_build_facts_stock_fetch_failure_is_missing(fake_deps):
    f = build_facts(D, WL + [{"symbol": "BOZUK.IS", "market": "bist"}], SETTINGS, fake_deps, DAYS)
    assert any("BOZUK" in m for m in f["missing"])
    assert f["stocks"][1] == {"symbol": "BOZUK.IS", "display": "BOZUK", "missing": True}


def test_build_facts_us_only_watchlist(fake_deps):
    calls = []
    fake_deps.kap_fetch = lambda *a: calls.append(a) or ([], [])
    f = build_facts(D, [{"symbol": "AAPL", "market": "us"}], SETTINGS, fake_deps, DAYS)
    assert f["kap"] == [] and "izleme listesinde BIST hissesi yok" in f["missing"]
    assert calls == [] and f["themes"] == []


def test_build_facts_dedupes_kap_and_survives_adapter_failures(fake_deps):
    def item(s):
        return {"id": "kap:9", "kind": "kap", "symbols": [s], "title": "x"}

    fake_deps.kap_fetch = lambda t, s, e: ([item("A"), item("B")], ["KAP uyarı"])

    def boom(*a):
        raise RuntimeError("x")

    fake_deps.news_fetch = boom
    fake_deps.evds_fetch = boom
    f = build_facts(D, WL, SETTINGS, fake_deps, DAYS)
    assert len(f["kap"]) == 1 and f["kap"][0]["symbols"] == ["A", "B"]
    assert "KAP uyarı" in f["errors"] and any(e.startswith("Haber") for e in f["errors"])
    assert any("EVDS" in m for m in f["missing"])
