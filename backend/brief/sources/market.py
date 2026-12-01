"""Piyasa kotasyonları: BIST, sektör endeksleri, küresel göstergeler (hedef gün D'de kesilir)."""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Callable

import pandas as pd

from backend.brief.calendar import final_bar_day
from backend.data_fetcher import fetch_macro_series

# (key, ad, yahoo_sembolü, grup)
MARKET_SYMBOLS: list[tuple[str, str, str, str]] = [
    ("XU100", "BIST 100", "XU100.IS", "bist"),
    ("XU030", "BIST 30", "XU030.IS", "bist"),
    ("XBANK", "BIST Bankacılık", "XBANK.IS", "sector"),
    ("XUSIN", "BIST Sınai", "XUSIN.IS", "sector"),
    # XUTEK, XULAS, XGIDA, XELKT, XHOLD, XGMYO: Yahoo 01.12.2026'da veri döndürmediği için çıkarıldı.
    ("SPX", "S&P 500", "^GSPC", "global"),
    ("NDX", "Nasdaq Bileşik", "^IXIC", "global"),
    ("DJI", "Dow Jones", "^DJI", "global"),
    ("DAX", "DAX", "^GDAXI", "global"),
    ("FTSE", "FTSE 100", "^FTSE", "global"),
    ("N225", "Nikkei 225", "^N225", "global"),
    ("DXY", "Dolar Endeksi", "DX-Y.NYB", "global"),
    ("USDTRY", "USD/TRY", "USDTRY=X", "global"),
    ("EURTRY", "EUR/TRY", "EURTRY=X", "global"),
    ("GOLD", "Altın (ons)", "GC=F", "global"),
    ("BRENT", "Brent petrol", "BZ=F", "global"),
    ("NATGAS", "Doğalgaz", "NG=F", "global"),
    ("US10Y", "ABD 10 yıllık tahvil faizi", "^TNX", "global"),
]


def fetch_macro_series_3mo(symbol: str) -> pd.DataFrame:
    return fetch_macro_series(symbol, period="3mo")


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _missing(key: str, name: str, symbol: str, group: str) -> dict:
    return {"key": key, "name": name, "symbol": symbol, "group": group, "close": None,
            "change_pct": None, "volume": None, "as_of": None, "missing": True}


def quote_from_history(key: str, name: str, symbol: str, group: str,
                       df: pd.DataFrame, d: date) -> dict:
    """D'de kesilmiş son iki kapanıştan kotasyon; D'den sonraki çubuk hesaba girmez."""
    if df is None or df.empty or "Close" not in df.columns:
        return _missing(key, name, symbol, group)
    cut = df[df.index.normalize() <= pd.Timestamp(d)]
    closes = cut["Close"].dropna()
    if closes.empty:
        return _missing(key, name, symbol, group)
    last = float(closes.iloc[-1])
    change = None
    if len(closes) >= 2:
        prev = float(closes.iloc[-2])
        if prev:
            change = (last / prev - 1) * 100
    volume = _num(cut["Volume"].loc[closes.index[-1]]) if "Volume" in cut.columns else None
    return {"key": key, "name": name, "symbol": symbol, "group": group, "close": last,
            "change_pct": change, "volume": volume,
            "as_of": closes.index[-1].date().isoformat(), "missing": False}


def market_quotes(d: date,
                  fetch: Callable[[str], pd.DataFrame] = fetch_macro_series_3mo,
                  now: datetime | None = None) -> list[dict]:
    """`now`: üretim anı; küresel serilerde henüz kesinleşmemiş D çubuğu atılır (final_bar_day)."""
    out = []
    for key, name, symbol, group in MARKET_SYMBOLS:
        cut = final_bar_day(d, now, is_bist=group != "global")
        try:
            out.append(quote_from_history(key, name, symbol, group, fetch(symbol), cut))
        except Exception:
            out.append(_missing(key, name, symbol, group))
    return out


def trading_days(df_xu100: pd.DataFrame) -> list[date]:
    if df_xu100 is None or df_xu100.empty:
        return []
    return sorted({ts.date() for ts in df_xu100.index})
