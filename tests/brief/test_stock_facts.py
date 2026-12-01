import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from backend.brief.calendar import IST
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


def test_non_bist_intraday_d_bar_dropped_until_d_plus_1_0100(make_bundle):
    d = date(2026, 12, 1)
    b = with_history(make_bundle(is_bist=False), periods=300, end="2026-12-01")
    early = stock_facts(b, d, now=datetime(2026, 12, 1, 18, 31, tzinfo=IST))
    assert early["as_of"] == "2026-11-30" and early["has_bar_on_d"] is False
    late = stock_facts(b, d, now=datetime(2026, 12, 2, 2, 0, tzinfo=IST))
    assert late["as_of"] == "2026-12-01" and late["has_bar_on_d"] is True


def test_bist_d_bar_kept_at_brief_time(make_bundle):
    b = with_history(make_bundle(is_bist=True, currency="TRY", financial_currency="TRY"),
                     periods=300, end="2026-12-01")
    f = stock_facts(b, date(2026, 12, 1), now=datetime(2026, 12, 1, 18, 31, tzinfo=IST))
    assert f["as_of"] == "2026-12-01" and f["has_bar_on_d"] is True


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


def test_bars_after_d_do_not_reach_facts(make_bundle):
    d = date(2026, 12, 1)
    base = with_history(make_bundle(), periods=300, end="2026-12-01")
    extended = with_history(make_bundle(), periods=300, end="2026-12-01")
    h = extended["history"]
    spike = h.iloc[[-1]].copy()
    spike.index = pd.DatetimeIndex([pd.Timestamp("2026-12-02")])
    spike[["Open", "High", "Low", "Close"]] = 500.0
    spike["Volume"] = 50_000_000.0
    extended["history"] = pd.concat([h, spike])
    extended["benchmark"] = extended["history"].copy()

    a = stock_facts(base, d, price_now=100.0)
    b = stock_facts(extended, d, price_now=100.0)
    for key in ("price", "prev_close", "change_pct", "as_of", "vol_ratio_20", "ma", "rsi14",
                "macd", "macd_signal", "macd_hist", "atr14", "dist_high_52w_pct"):
        assert b[key] == a[key], key
    assert b["as_of"] == "2026-12-01" and b["has_bar_on_d"] is True
