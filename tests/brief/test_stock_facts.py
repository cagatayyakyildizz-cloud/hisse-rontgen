import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from backend.brief.stock_facts import ema_values, fund_facts, stock_facts, truncate_bundle


def make_history(periods: int, end: str, start_price: float = 50.0, last_volume_mult: float = 1.0) -> pd.DataFrame:
    idx = pd.bdate_range(end=end, periods=periods)
    close = start_price + np.arange(periods) * 0.2
    vol = np.full(periods, 1_000_000.0)
    vol[-1] *= last_volume_mult
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": vol}, index=idx)


def with_history(bundle: dict, periods: int, end: str, last_volume_mult: float = 1.0) -> dict:
    h = make_history(periods, end, last_volume_mult=last_volume_mult)
    bundle.update(history=h, benchmark=h.copy(), usdtry=pd.DataFrame(),
                  benchmark_name="Test Endeks", benchmark_symbol="TEST.IDX")
    return bundle


def test_truncate_drops_bars_after_d(make_bundle):
    b = with_history(make_bundle(), periods=300, end="2026-12-02")
    t = truncate_bundle(b, date(2026, 12, 1))
    assert t["history"].index[-1].date() == date(2026, 12, 1) and b["history"].index[-1].date() == date(2026, 12, 2)


def test_stock_facts_has_no_score_keys(make_bundle):
    f = stock_facts(with_history(make_bundle(), periods=300, end="2026-12-01"), date(2026, 12, 1))
    flat = json.dumps(f)
    for bad in ("score", "composite", "piotroski", "minervini"):
        assert bad not in flat


def test_ema_matches_pandas():
    s = pd.Series(range(1, 301), dtype=float)
    assert ema_values(s)["ema20"] == pytest.approx(s.ewm(span=20, adjust=False).mean().iloc[-1])
    assert ema_values(s[:30])["ema50"] is None


def test_volume_ratio_on_spike_day(make_bundle):
    f = stock_facts(with_history(make_bundle(), periods=300, end="2026-12-01", last_volume_mult=3), date(2026, 12, 1))
    assert f["vol_ratio_20"] == pytest.approx(3.0, rel=0.01)


def test_stock_facts_no_bar_on_d(make_bundle):
    f = stock_facts(with_history(make_bundle(), periods=300, end="2026-11-27"), date(2026, 12, 1))
    assert f["has_bar_on_d"] is False and f["as_of"] == "2026-11-27"


def test_stock_facts_short_history(make_bundle):
    f = stock_facts(with_history(make_bundle(), periods=40, end="2026-12-01"), date(2026, 12, 1))
    assert f["ma"]["sma200"] is None and f["price"] is not None


def test_fund_multiples_scaled_to_d_price():
    fund = {"valuation": {"pe": 10.0, "pb": 2.0, "ev_ebitda": 5.0}, "market_cap_fin": 100.0,
            "enterprise_value_fin": 150.0, "data_as_of": {"income_ttm_through": "2026-09-30"},
            "growth": {}, "profitability": {}, "balance_health": {}, "is_financial": False}
    ff = fund_facts(fund, price_d=90.0, price_now=100.0)
    assert ff["pe"] == pytest.approx(9.0) and ff["pb"] == pytest.approx(1.8)
    assert ff["ev_ebitda"] == pytest.approx((150 - 10) / 30)
