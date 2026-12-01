from backend.brief.diff import stock_events


def sf(**o):
    base = {
        "symbol": "THYAO.IS", "display": "THYAO", "price": 100.0, "rsi14": 50.0,
        "macd": 0.2, "macd_signal": 0.1, "vol_ratio_20": 1.0,
        "ma": {"sma50": 90.0, "sma200": 80.0, "ema20": 12.0, "ema50": 11.0},
        "stage": 2, "stage_label": "Evre 2", "fund": {"period": "2026-06-30"},
    }
    base.update(o)
    return base


def kinds(ev):
    return [e["kind"] for e in ev]


def test_rsi_cross_up_70():
    ev = stock_events(sf(rsi14=68.2), sf(rsi14=71.5))
    assert [e["kind"] for e in ev] == ["rsi_cross_70_up"]
    assert ev[0]["text"] == "RSI 70'in üzerine çıktı (68,2 → 71,5)."
    assert ev[0]["data"] == {"from": 68.2, "to": 71.5}


def test_rsi_other_crosses():
    assert kinds(stock_events(sf(rsi14=72), sf(rsi14=65))) == ["rsi_cross_70_down"]
    assert kinds(stock_events(sf(rsi14=32), sf(rsi14=28))) == ["rsi_cross_30_down"]
    assert kinds(stock_events(sf(rsi14=28), sf(rsi14=33))) == ["rsi_cross_30_up"]
    assert stock_events(sf(rsi14=72), sf(rsi14=75)) == []


def test_macd_cross_up():
    assert kinds(stock_events(sf(macd=-0.1, macd_signal=0.0), sf(macd=0.2, macd_signal=0.1))) == ["macd_cross_up"]


def test_macd_cross_down():
    assert kinds(stock_events(sf(macd=0.2, macd_signal=0.1), sf(macd=-0.1, macd_signal=0.0))) == ["macd_cross_down"]


def test_ema_and_sma_crosses():
    prev = sf(price=99, ma=dict(sma50=100, sma200=90, ema20=10, ema50=11))
    cur = sf(price=101, ma=dict(sma50=100, sma200=90, ema20=12, ema50=11))
    assert set(kinds(stock_events(prev, cur))) == {"price_cross_sma50_up", "ema20_50_cross_up"}


def test_sma200_down_and_ema_down():
    prev = sf(price=101, ma=dict(sma50=50, sma200=100, ema20=12, ema50=11))
    cur = sf(price=99, ma=dict(sma50=50, sma200=100, ema20=10, ema50=11))
    assert kinds(stock_events(prev, cur)) == ["ema20_50_cross_down", "price_cross_sma200_down"]


def test_new_financials_and_stage_change():
    ev = stock_events(sf(stage=1, fund=dict(period="2026-06-30")), sf(stage=2, fund=dict(period="2026-09-30")))
    assert set(kinds(ev)) == {"stage_change", "new_financials"}
    nf = next(e for e in ev if e["kind"] == "new_financials")
    assert "30.06.2026 → 30.09.2026" in nf["text"]
    assert nf["data"] == {"from": "2026-06-30", "to": "2026-09-30"}


def test_new_financials_unparseable_period_falls_back():
    ev = stock_events(sf(fund=dict(period="2026Q2")), sf(fund=dict(period="2026Q3")))
    assert "2026Q2 → 2026Q3" in ev[0]["text"]


def test_stage_change_text_uses_labels():
    ev = stock_events(sf(stage=1, stage_label="Evre 1"), sf(stage=2, stage_label="Evre 2"))
    assert "Evre 1" in ev[0]["text"] and "Evre 2" in ev[0]["text"]


def test_new_financials_needs_both_periods():
    assert stock_events(sf(fund=None), sf(fund=dict(period="2026-09-30"))) == []
    assert stock_events(sf(fund=dict(period=None)), sf(fund=dict(period="2026-09-30"))) == []


def test_unusual_volume_threshold_inclusive():
    ev = stock_events(None, sf(vol_ratio_20=2.0))
    assert kinds(ev) == ["unusual_volume"]
    assert stock_events(None, sf(vol_ratio_20=1.99)) == []
    assert "2,5 katı" in stock_events(None, sf(vol_ratio_20=2.5))[0]["text"]


def test_none_values_and_no_prev_are_safe():
    assert kinds(stock_events(None, sf(vol_ratio_20=2.5, rsi14=None))) == ["unusual_volume"]
    assert stock_events(sf(rsi14=None, ma=None), sf(rsi14=None, ma=None)) == []


def test_no_change_no_events():
    assert stock_events(sf(), sf()) == []
