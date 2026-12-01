import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from backend import storage
from backend.brief import facts as facts_mod
from backend.brief.calendar import IST
from backend.brief.facts import Deps, build_facts
from backend.brief.sources import kap as kap_mod
from backend.brief.sources import news as news_mod
from backend.brief.sources.market import fetch_macro_series_3mo
from backend.brief.stock_facts import stock_facts
from tests.brief.conftest import prev_thyao
from tests.brief.test_stock_facts import make_history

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


# ---- gercek stock_facts -> stock_events zinciri (stock_facts patch'siz)

def _real_deps(bundle):
    from backend.brief.facts import Deps
    return Deps(fetch_bundle=lambda s, m: bundle, market_fetch=lambda s: pd.DataFrame(),
                kap_fetch=lambda *a: ([], []), news_fetch=lambda *a: ({"company": [], "general": []}, []),
                evds_fetch=lambda d: {"items": [], "error": None})


def test_build_facts_real_stock_facts_chain(make_bundle):
    idx = pd.bdate_range(end="2026-12-01", periods=300)
    close = 50.0 + np.arange(300) * 0.2 + (np.arange(300) % 3 == 0) * 0.3
    vol = np.full(300, 1_000_000.0)
    vol[-1] *= 3
    hist = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                         "Volume": vol}, index=idx)
    b = make_bundle()
    b.update(history=hist, benchmark=hist.copy(), usdtry=pd.DataFrame(),
             benchmark_name="Test Endeks", benchmark_symbol="TEST.IDX")
    prev = stock_facts(b, date(2026, 11, 30))
    assert prev["symbol"] == "TEST" and prev["rsi14"] is not None
    prev["rsi14"] = 68.0
    storage.save_brief("2026-11-30", "ok", "rules", None, "", {"stocks": [prev]}, [])
    f = build_facts(D, [{"symbol": "TEST", "market": "us"}], SETTINGS, _real_deps(b), DAYS)
    st = f["stocks"][0]
    assert st["symbol"] == "TEST" and st["has_bar_on_d"] is True
    kinds = [e["kind"] for e in st["events"]]
    assert "rsi_cross_70_up" in kinds and "unusual_volume" in kinds
    dumped = json.dumps(f)
    for bad in ("score", "composite", "piotroski", "minervini"):
        assert bad not in dumped


def test_source_status_ok_and_skipped(fake_deps):
    assert build_facts(D, WL, SETTINGS, fake_deps, DAYS)["source_status"] == {"kap": "ok", "news": "ok"}
    f = build_facts(D, [{"symbol": "AAPL", "market": "us"}], SETTINGS, fake_deps, DAYS)
    assert f["source_status"] == {"kap": "skipped", "news": "ok"}


def test_source_status_failed(fake_deps):
    fake_deps.kap_fetch = lambda t, s, e: ([], ["KAP THYAO: ReadTimeout: x"])

    def boom(*a):
        raise RuntimeError("x")

    fake_deps.news_fetch = boom
    assert build_facts(D, WL, SETTINGS, fake_deps, DAYS)["source_status"] == {"kap": "failed", "news": "failed"}

    two = WL + [{"symbol": "ASELS.IS", "market": "bist"}]
    fake_deps.kap_fetch = lambda t, s, e: ([], [kap_mod.BLOCKED_MSG])  # tek mesaja indirgenmis 403
    n_req = len(two) + len(news_mod.GENERAL_FEEDS)
    fake_deps.news_fetch = lambda st, s, e: ({"company": [], "general": []}, [f"Haber {i}: Timeout" for i in range(n_req)])
    assert build_facts(D, two, SETTINGS, fake_deps, DAYS)["source_status"] == {"kap": "failed", "news": "failed"}

    fake_deps.kap_fetch = lambda t, s, e: (_ for _ in ()).throw(RuntimeError("istemci"))
    assert build_facts(D, WL, SETTINGS, fake_deps, DAYS)["source_status"]["kap"] == "failed"


def test_source_status_partial(fake_deps):
    two = WL + [{"symbol": "ASELS.IS", "market": "bist"}]
    fake_deps.kap_fetch = lambda t, s, e: ([], ["KAP ASELS: ReadTimeout: x"])  # THYAO yaniti bos ama basarili
    news_item = {"id": "news:1", "kind": "news", "symbols": [], "title": "t", "source": "AA", "url": "",
                 "published": None, "subject": None, "summary_untrusted": "", "related_sources": []}
    fake_deps.news_fetch = lambda st, s, e: ({"company": [], "general": [news_item]}, ["Haber AA Ekonomi: Timeout"])
    f = build_facts(D, two, SETTINGS, fake_deps, DAYS)
    assert f["source_status"] == {"kap": "partial", "news": "partial"}
    fake_deps.kap_fetch = lambda t, s, e: ([], ["KAP IGS listesi: HTTPError: x"])  # kod cozumu yok, istekler basarili
    assert build_facts(D, two, SETTINGS, fake_deps, DAYS)["source_status"]["kap"] == "partial"


EARLY = datetime(2026, 12, 1, 18, 31, tzinfo=IST)


def test_build_facts_drops_intraday_global_quotes_before_d_plus_1_0100(fake_deps):
    f = build_facts(D, WL, SETTINGS, fake_deps, DAYS, now=EARLY)
    q = {x["key"]: x for x in f["market"] + f["sectors"]}
    assert q["SPX"]["as_of"] == "2026-11-30" and q["XU100"]["as_of"] == "2026-12-01"
    assert q["XBANK"]["as_of"] == "2026-12-01"
    assert f["generated_at"] == EARLY.isoformat(timespec="seconds")
    late = build_facts(D, WL, SETTINGS, fake_deps, DAYS, now=datetime(2026, 12, 2, 2, 0, tzinfo=IST))
    assert {x["key"]: x for x in late["market"]}["SPX"]["as_of"] == "2026-12-01"


def test_build_facts_drops_intraday_non_bist_stock_bar_before_d_plus_1_0100(make_bundle):
    early = EARLY
    hist = make_history(300, "2026-12-01")
    b = make_bundle()  # is_bist=False
    b.update(history=hist, benchmark=hist.copy(), usdtry=pd.DataFrame())
    us = [{"symbol": "TEST", "market": "us"}]
    st = build_facts(D, us, SETTINGS, _real_deps(b), DAYS, now=early)["stocks"][0]
    assert st["as_of"] == "2026-11-30" and st["has_bar_on_d"] is False
    st = build_facts(D, us, SETTINGS, _real_deps(b), DAYS, now=datetime(2026, 12, 2, 2, 0, tzinfo=IST))["stocks"][0]
    assert st["as_of"] == "2026-12-01" and st["has_bar_on_d"] is True


def test_deps_live_wires_real_functions_with_right_args(monkeypatch):
    calls = {}
    for name in ("fetch_kap", "fetch_news", "evds_latest", "fetch_stock_bundle"):
        monkeypatch.setattr(facts_mod, name, lambda *a, _n=name, **k: calls.setdefault(_n, (a, k)) and ("ok",))
    deps = Deps.live({"EVDS_API_KEY": "KEY"})
    s, e = object(), object()
    deps.kap_fetch(["THYAO"], s, e)
    deps.news_fetch([{"symbol": "X"}], s, e)
    deps.evds_fetch(D)
    deps.fetch_bundle("THYAO.IS", "bist")
    assert calls["fetch_kap"] == ((["THYAO"], s, e), {})
    assert calls["fetch_news"] == (([{"symbol": "X"}], s, e), {})
    assert calls["evds_latest"] == (("KEY", D), {})
    assert calls["fetch_stock_bundle"] == (("THYAO.IS", "bist"), {"force_refresh": True})
    assert deps.market_fetch is fetch_macro_series_3mo


def test_theme_return_cuts_at_d(fake_deps, monkeypatch):
    monkeypatch.setattr(facts_mod, "ref_themes", lambda m: {"T": ["A.IS", "B.IS"], "Bos": ["B.IS"]})

    def series(closes, last):
        return pd.DataFrame({"Close": closes, "Volume": 1.0}, index=pd.bdate_range(end=last, periods=len(closes)))

    data = {"A.IS": series([100.0, 102.0, 103.0, 200.0], "2026-12-02"),  # D+1 bari yok sayilmali
            "B.IS": series([100.0, 90.0], "2026-11-30")}                  # D bari yok: katki yok
    fake_deps.market_fetch = lambda s: data.get(s, series([1.0, 2.0], "2026-12-01"))
    f = build_facts(D, WL, SETTINGS, fake_deps, DAYS)
    assert f["themes"] == [{"theme": "T", "ret_1d": pytest.approx((103.0 / 102.0 - 1) * 100)}]


def test_evds_error_goes_to_missing_and_errors(fake_deps):
    fake_deps.evds_fetch = lambda d: {"items": [], "error": "EVDS anahtarı tanımlı değil"}
    f = build_facts(D, WL, SETTINGS, fake_deps, DAYS)
    assert "EVDS anahtarı tanımlı değil" in f["missing"] and "EVDS anahtarı tanımlı değil" in f["errors"]
