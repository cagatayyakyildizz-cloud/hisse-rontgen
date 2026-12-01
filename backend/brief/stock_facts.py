"""Hisse olgulari: D gununde kesilmis, puansiz teknik + temel veri paketi."""
from __future__ import annotations

import logging
import math
from datetime import date, datetime
from typing import Any

import pandas as pd

from backend.brief.calendar import final_bar_day
from backend.fundamental import analyze_fundamental
from backend.market_info import earnings_info
from backend.technical import analyze_technical

log = logging.getLogger(__name__)

TMS29_NOTE = "TMS 29 enflasyon muhasebesi uygulanmış olabilir; nominal büyüme oranlarını dikkatle okuyun."
AS_OF_NOTE = "üretim anındaki son durum"
_SERIES_KEYS = ("history", "benchmark", "usdtry")


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def truncate_bundle(bundle: dict, d: date) -> dict:
    """history/benchmark/usdtry serilerini `index.date <= d` ile keser (sig kopya)."""
    out = dict(bundle)
    for key in _SERIES_KEYS:
        df = bundle.get(key)
        if isinstance(df, pd.DataFrame) and not df.empty:
            out[key] = df[df.index.date <= d]
    return out


def ema_values(close: pd.Series) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for n in (20, 50, 200):
        out[f"ema{n}"] = _num(close.ewm(span=n, adjust=False).mean().iloc[-1]) if len(close) >= n else None
    return out


def fund_facts(fund: dict | None, price_d: float | None, price_now: float | None) -> dict | None:
    """Temel olgular; fiyat carpanlari D kapanisina olceklenir. Eksik anahtarlara toleransli."""
    if not fund:
        return None
    val = fund.get("valuation") or {}
    growth = fund.get("growth") or {}
    prof = fund.get("profitability") or {}
    bal = fund.get("balance_health") or {}
    ratio = None
    if price_d and price_now and price_now > 0:
        ratio = price_d / price_now

    def scaled(v: Any) -> float | None:
        v = _num(v)
        if v is None:
            return None
        return v * ratio if ratio is not None else v

    ev_ebitda = _num(val.get("ev_ebitda"))
    ev_now, mcap_now = _num(fund.get("enterprise_value_fin")), _num(fund.get("market_cap_fin"))
    if ratio is not None and ev_ebitda and ev_now is not None and mcap_now is not None:
        ebitda = ev_now / ev_ebitda
        ev_ebitda = (ev_now + mcap_now * (ratio - 1)) / ebitda if ebitda else None
    return {
        "period": (fund.get("data_as_of") or {}).get("income_ttm_through"),
        "rev_yoy_pct": _num(growth.get("rev_yoy_pct")),
        "q_rev_yoy_pct": _num(growth.get("q_rev_yoy_pct")),
        "ni_yoy_pct": _num(growth.get("ni_yoy_pct")),
        "q_ni_yoy_pct": _num(growth.get("q_ni_yoy_pct")),
        "gross_margin_pct": _num(prof.get("gross_margin_pct")),
        "net_margin_pct": _num(prof.get("net_margin_pct")),
        "pe": scaled(val.get("pe")),
        "pb": scaled(val.get("pb")),
        "ev_ebitda": ev_ebitda,
        "net_debt_ebitda": _num(bal.get("net_debt_to_ebitda")),
        "is_financial": bool(fund.get("is_financial")),
        "tms29_note": None,
        "as_of_note": AS_OF_NOTE,
    }


def _name(bundle: dict) -> str:
    info = bundle.get("info") or {}
    return info.get("longName") or info.get("shortName") or bundle.get("display_symbol") or bundle.get("symbol") or ""


def stock_facts(bundle: dict, d: date, price_now: float | None = None, now: datetime | None = None) -> dict:
    """`now`: üretim anı; BIST dışı hissede henüz kesinleşmemiş D çubuğu atılır (final_bar_day)."""
    full_hist = bundle.get("history")
    if price_now is None and isinstance(full_hist, pd.DataFrame) and not full_hist.empty:
        price_now = _num(full_hist["Close"].iloc[-1])
    is_bist = bool(bundle.get("is_bist"))
    tb = truncate_bundle(bundle, final_bar_day(d, now, is_bist))
    hist = tb.get("history")
    has_hist = isinstance(hist, pd.DataFrame) and not hist.empty

    tech: dict = {}
    if has_hist:
        try:
            tech = analyze_technical(tb, include_charts=False)
        except Exception:
            log.exception("analyze_technical basarisiz: %s", bundle.get("symbol"))

    price = prev_close = change = high = low = volume = vol_ratio = None
    as_of = None
    ma: dict[str, float | None] = {k: None for k in ("sma20", "sma50", "sma200", "ema20", "ema50", "ema200")}
    if has_hist:
        close = hist["Close"]
        as_of = hist.index[-1].strftime("%Y-%m-%d")
        price = _num(close.iloc[-1])
        prev_close = _num(close.iloc[-2]) if len(close) >= 2 else None
        if price is not None and prev_close:
            change = (price / prev_close - 1.0) * 100.0
        high, low = _num(hist["High"].iloc[-1]), _num(hist["Low"].iloc[-1])
        volume = _num(hist["Volume"].iloc[-1])
        prev_vol = hist["Volume"].iloc[-21:-1].dropna()
        if volume is not None and len(prev_vol) == 20 and prev_vol.mean() > 0:
            vol_ratio = volume / float(prev_vol.mean())
        ma.update(ema_values(close))
    if tech:
        mav = tech.get("moving_averages") or {}
        for k in ("sma20", "sma50", "sma200"):
            ma[k] = _num(mav.get(k))
    osc = tech.get("oscillators") or {}
    rng = tech.get("range_52w") or {}
    wein = tech.get("weinstein") or {}
    stage = wein.get("stage") or None  # 0 = yetersiz haftalik veri
    stage_label = wein.get("label") if stage else None

    fund = None
    try:
        fund = fund_facts(analyze_fundamental(bundle, peers=None), price, price_now)
        if fund is not None and is_bist:
            fund["tms29_note"] = TMS29_NOTE
    except Exception:
        log.exception("analyze_fundamental basarisiz: %s", bundle.get("symbol"))
    earnings_next = None
    try:
        earnings_next = earnings_info(bundle).get("next_date")
    except Exception:
        log.exception("earnings_info basarisiz: %s", bundle.get("symbol"))

    avwap = tech.get("avwap") or {}
    return {
        "symbol": bundle.get("symbol"),
        "display": bundle.get("display_symbol") or bundle.get("symbol"),
        "name": _name(bundle),
        "is_bist": is_bist,
        "currency": bundle.get("currency_major") or bundle.get("currency"),
        "as_of": as_of,
        "has_bar_on_d": bool(has_hist and hist.index[-1].date() == d),
        "price": price,
        "prev_close": prev_close,
        "change_pct": change,
        "high": high,
        "low": low,
        "volume": volume,
        "vol_ratio_20": vol_ratio,
        "ma": ma,
        "rsi14": _num(osc.get("rsi14")),
        "macd": _num(osc.get("macd")),
        "macd_signal": _num(osc.get("macd_signal")),
        "macd_hist": _num(osc.get("macd_hist")),
        "atr14": _num((tech.get("volatility_risk") or {}).get("atr14")),
        "dist_high_52w_pct": _num(rng.get("dist_high_pct")),
        "dist_low_52w_pct": _num(rng.get("dist_low_pct")),
        "stage": stage,
        "stage_label": stage_label,
        "above_avwap_low": avwap.get("above_low") if avwap else None,
        "fund": fund,
        "earnings_next": earnings_next,
        "events": [],
    }
