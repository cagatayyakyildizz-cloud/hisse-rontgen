"""Dunden fark olaylari: iki StockFacts arasindaki esik/isaret degisimleri (saf)."""
from __future__ import annotations

from datetime import date
from typing import Any

VOL_RATIO_THRESHOLD = 2.0


def _tr(v: float, nd: int = 1) -> str:
    return f"{v:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _tr_date(s: str) -> str:
    try:
        return date.fromisoformat(s).strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return str(s)


def _ev(kind: str, text: str, data: dict) -> dict:
    return {"kind": kind, "text": text, "data": data}


def _sign_cross(prev: float | None, cur: float | None) -> str | None:
    """'up' (<=0 -> >0), 'down' (>=0 -> <0) ya da None."""
    if prev is None or cur is None:
        return None
    if prev <= 0 < cur:
        return "up"
    if prev >= 0 > cur:
        return "down"
    return None


def _diff(a: Any, b: Any) -> float | None:
    return None if a is None or b is None else a - b


def _rsi_events(prev: dict, cur: dict) -> list[dict]:
    p, c = prev.get("rsi14"), cur.get("rsi14")
    if p is None or c is None:
        return []
    data = {"from": p, "to": c}
    span = f"({_tr(p)} → {_tr(c)})"
    out = []
    if p <= 70 < c:
        out.append(_ev("rsi_cross_70_up", f"RSI 70'in üzerine çıktı {span}.", data))
    if p > 70 >= c:
        out.append(_ev("rsi_cross_70_down", f"RSI 70'in altına indi {span}.", data))
    if p >= 30 > c:
        out.append(_ev("rsi_cross_30_down", f"RSI 30'un altına indi {span}.", data))
    if p < 30 <= c:
        out.append(_ev("rsi_cross_30_up", f"RSI 30'un üzerine çıktı {span}.", data))
    return out


def _macd_events(prev: dict, cur: dict) -> list[dict]:
    p = _diff(prev.get("macd"), prev.get("macd_signal"))
    c = _diff(cur.get("macd"), cur.get("macd_signal"))
    d = _sign_cross(p, c)
    data = {"from": p, "to": c}
    if d == "up":
        return [_ev("macd_cross_up", "MACD sinyal çizgisini yukarı kesti.", data)]
    if d == "down":
        return [_ev("macd_cross_down", "MACD sinyal çizgisini aşağı kesti.", data)]
    return []


def _ema_events(prev: dict, cur: dict) -> list[dict]:
    pm, cm = prev.get("ma") or {}, cur.get("ma") or {}
    p = _diff(pm.get("ema20"), pm.get("ema50"))
    c = _diff(cm.get("ema20"), cm.get("ema50"))
    d = _sign_cross(p, c)
    data = {"from": p, "to": c}
    if d == "up":
        return [_ev("ema20_50_cross_up", "EMA20, EMA50'yi yukarı kesti.", data)]
    if d == "down":
        return [_ev("ema20_50_cross_down", "EMA20, EMA50'yi aşağı kesti.", data)]
    return []


def _price_ma_events(prev: dict, cur: dict, name: str) -> list[dict]:
    key = name.lower()
    pm, cm = prev.get("ma") or {}, cur.get("ma") or {}
    p = _diff(prev.get("price"), pm.get(key))
    c = _diff(cur.get("price"), cm.get(key))
    d = _sign_cross(p, c)
    if d is None:
        return []
    data = {"price": cur.get("price"), key: cm.get(key)}
    lvl, price = _tr(cm[key], 2), _tr(cur["price"], 2)
    if d == "up":
        return [_ev(f"price_cross_{key}_up", f"Fiyat {name}'nin üzerine çıktı ({price} > {lvl}).", data)]
    return [_ev(f"price_cross_{key}_down", f"Fiyat {name}'nin altına indi ({price} < {lvl}).", data)]


def _stage_events(prev: dict, cur: dict) -> list[dict]:
    p, c = prev.get("stage"), cur.get("stage")
    if p is None or c is None or p == c:
        return []
    pl, cl = prev.get("stage_label") or f"Evre {p}", cur.get("stage_label") or f"Evre {c}"
    return [_ev("stage_change", f"Weinstein evresi değişti: {pl} → {cl}.", {"from": p, "to": c})]


def _volume_events(cur: dict) -> list[dict]:
    r = cur.get("vol_ratio_20")
    if r is None or r < VOL_RATIO_THRESHOLD:
        return []
    return [_ev("unusual_volume", f"Hacim 20 günlük ortalamanın {_tr(r)} katı.", {"ratio": r})]


def _financial_events(prev: dict, cur: dict) -> list[dict]:
    pf, cf = prev.get("fund"), cur.get("fund")
    if not pf or not cf:
        return []
    p, c = pf.get("period"), cf.get("period")
    if p is None or c is None or p == c:
        return []
    return [_ev("new_financials", f"Yeni finansal dönem verisi geldi ({_tr_date(p)} → {_tr_date(c)}).", {"from": p, "to": c})]


def stock_events(prev: dict | None, cur: dict) -> list[dict]:
    """prev -> cur olaylari; sira sabit. prev None ise yalnizca unusual_volume."""
    if prev is None:
        return _volume_events(cur)
    return [
        *_rsi_events(prev, cur),
        *_macd_events(prev, cur),
        *_ema_events(prev, cur),
        *_price_ma_events(prev, cur, "SMA50"),
        *_price_ma_events(prev, cur, "SMA200"),
        *_stage_events(prev, cur),
        *_volume_events(cur),
        *_financial_events(prev, cur),
    ]
