"""Brif testleri icin agsiz sahte Deps fixture'lari (Task 8; Task 12 de kullanir)."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from backend.brief import facts as facts_mod
from backend.brief.facts import Deps

IST = ZoneInfo("Europe/Istanbul")


def sample_stock(symbol="THYAO.IS", **over) -> dict:
    base = {
        "symbol": symbol, "display": symbol.replace(".IS", ""), "name": "Turk Hava Yollari", "is_bist": True,
        "currency": "TRY", "as_of": "2026-12-01", "has_bar_on_d": True,
        "price": 300.0, "prev_close": 295.0, "change_pct": 1.7, "high": 301.0, "low": 296.0,
        "volume": 1e6, "vol_ratio_20": 1.0,
        "ma": {k: None for k in ("sma20", "sma50", "sma200", "ema20", "ema50", "ema200")},
        "rsi14": 60.0, "macd": None, "macd_signal": None, "macd_hist": None, "atr14": None,
        "dist_high_52w_pct": None, "dist_low_52w_pct": None, "stage": 2, "stage_label": "Evre 2",
        "above_avwap_low": None, "fund": None, "earnings_next": None, "events": [],
    }
    base.update(over)
    return base


def prev_thyao(**over) -> dict:
    return sample_stock(as_of="2026-11-30", **over)


def _series(days=5, last="2026-12-01", step=1.0) -> pd.DataFrame:
    idx = pd.bdate_range(end=last, periods=days)
    close = [100.0 + i * step for i in range(days)]
    return pd.DataFrame({"Close": close, "Volume": [1e6] * days}, index=idx)


def _kap_item(i, sym) -> dict:
    return {"id": f"kap:{i}", "kind": "kap", "symbols": [sym], "title": f"KAP {i}", "source": "KAP", "url": "",
            "published": datetime(2026, 12, 1, 10, 0, tzinfo=IST).isoformat(), "subject": None,
            "summary_untrusted": "", "related_sources": []}


def make_fake_deps(monkeypatch, **stock_overrides) -> Deps:
    """Ag yok: bundle yerine {"symbol"} doner, stock_facts hazir olgu uretir (BOZUK* semboller hata verir)."""

    def fetch_bundle(symbol, market):
        if symbol.startswith("BOZUK"):
            raise RuntimeError("veri yok")
        return {"symbol": symbol}

    def fake_stock_facts(bundle, d, price_now=None, now=None):
        sym = bundle["symbol"]
        return sample_stock(sym, is_bist=sym.endswith(".IS"), **stock_overrides)

    monkeypatch.setattr(facts_mod, "stock_facts", fake_stock_facts)
    return Deps(
        fetch_bundle=fetch_bundle,
        market_fetch=lambda symbol: _series(),
        kap_fetch=lambda tickers, s, e: ([_kap_item(1, tickers[0]), _kap_item(2, tickers[0])], []),
        news_fetch=lambda stocks, s, e: ({"company": [], "general": []}, []),
        evds_fetch=lambda d: {"items": [], "error": None},
    )


@pytest.fixture
def fake_deps(monkeypatch):
    return make_fake_deps(monkeypatch)


@pytest.fixture
def fake_deps_with(monkeypatch):
    """Fabrika: fake_deps_with(rsi14=72.0) -> Deps (hisse olgulari uzerine yazilir)."""
    return lambda **over: make_fake_deps(monkeypatch, **over)
