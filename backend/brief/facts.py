"""Olgu paketi: hedef gün D için tüm kaynaklardan tek bir JSON-uyumlu sözlük üretir."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable

import pandas as pd

from backend import storage
from backend.brief.calendar import IST, news_window, parse_brief_time, skipped_days
from backend.brief.diff import stock_events
from backend.brief.sources.kap import BLOCKED_MSG, fetch_kap
from backend.brief.sources.macro import evds_latest, upcoming_ppk
from backend.brief.sources.market import fetch_macro_series_3mo, market_quotes
from backend.brief.sources.news import GENERAL_FEEDS, fetch_news
from backend.brief.stock_facts import stock_facts
from backend.data_fetcher import fetch_stock_bundle
from backend.reference_data import themes as ref_themes

log = logging.getLogger(__name__)

# kap._error_message biçimleri: "KAP IGS listesi: ...", "KAP istemci: ..."
KAP_IGS_ERR_PREFIX = "KAP IGS listesi:"
KAP_CLIENT_ERR_PREFIX = "KAP istemci:"


@dataclass
class Deps:
    fetch_bundle: Callable[[str, str], dict]
    market_fetch: Callable[[str], pd.DataFrame]
    kap_fetch: Callable[[list[str], datetime, datetime], tuple[list[dict], list[str]]]
    news_fetch: Callable[[list[dict], datetime, datetime], tuple[dict, list[str]]]
    evds_fetch: Callable[[date], dict]

    @classmethod
    def live(cls, settings: dict) -> "Deps":
        key = settings.get("EVDS_API_KEY")
        return cls(
            fetch_bundle=lambda symbol, market: fetch_stock_bundle(symbol, market, force_refresh=True),
            market_fetch=fetch_macro_series_3mo,
            kap_fetch=lambda tickers, start, end: fetch_kap(tickers, start, end),
            news_fetch=lambda stocks, start, end: fetch_news(stocks, start, end),
            evds_fetch=lambda d: evds_latest(key, d),
        )


def _display(symbol: str) -> str:
    return symbol[:-3] if symbol.upper().endswith(".IS") else symbol


def _sector_key(q: dict) -> tuple:
    c = q.get("change_pct")
    return (c is None, -(c or 0.0))


def _theme_returns(d: date, deps: Deps) -> list[dict]:
    cache: dict[str, float | None] = {}

    def ret(symbol: str) -> float | None:
        if symbol not in cache:
            cache[symbol] = None
            try:
                df = deps.market_fetch(symbol)
                if df is not None and not df.empty and "Close" in df.columns:
                    cut = df[df.index.normalize() <= pd.Timestamp(d)]["Close"].dropna()
                    if len(cut) >= 2 and cut.index[-1].date() == d and cut.iloc[-2]:
                        cache[symbol] = (float(cut.iloc[-1]) / float(cut.iloc[-2]) - 1) * 100
            except Exception:
                log.exception("tema hissesi alinamadi: %s", symbol)
        return cache[symbol]

    out = []
    for name, members in ref_themes("bist").items():
        rets = [r for r in (ret(s) for s in members) if r is not None]
        if rets:
            out.append({"theme": name, "ret_1d": sum(rets) / len(rets)})
    return out


def _merge_kap(items: list[dict]) -> list[dict]:
    """Ortak bildirimler aynı id ile birden çok kodda gelebilir: id'ye göre tekilleştir."""
    by_id: dict[str, dict] = {}
    for it in items:
        cur = by_id.get(it["id"])
        if cur is None:
            by_id[it["id"]] = {**it, "symbols": list(it.get("symbols") or [])}
        else:
            for s in it.get("symbols") or []:
                if s not in cur["symbols"]:
                    cur["symbols"].append(s)
    return list(by_id.values())


def _drop_seen(kind: str, items: list[dict], d: date) -> list[dict]:
    seen = storage.seen_before(kind, [i["id"] for i in items], d.isoformat())
    return [i for i in items if i["id"] not in seen]


def _source_status(errs: list[str], n_items: int, n_requests: int, fatal: bool = False) -> str:
    """Kaynak durumu (adaptör hata listesinden): hata yoksa "ok"; hiç öğe gelmemiş ve tüm istekler
    (ya da istemcinin kendisi) başarısızsa "failed"; aksi halde "partial"."""
    if not errs:
        return "ok"
    if n_items == 0 and (fatal or len(errs) >= n_requests):
        return "failed"
    return "partial"


def _kap_status(errs: list[str], n_items: int, n_tickers: int) -> str:
    # IGS kod listesi hatası tek başına istek hatası değildir (kodla yeniden denenir); 403/503 ve
    # istemci hatası tek mesaja indirgendiği için tüm istekleri kapsar.
    requests_failed = [e for e in errs if not e.startswith(KAP_IGS_ERR_PREFIX)]
    fatal = any(e == BLOCKED_MSG or e.startswith(KAP_CLIENT_ERR_PREFIX) for e in errs)
    status = _source_status(requests_failed, n_items, n_tickers, fatal)
    return "partial" if status == "ok" and errs else status


def _ist(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(IST)
    return now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)


def _err(label: str, exc: Exception) -> str:
    return f"{label}: {type(exc).__name__}: {str(exc)[:120]}"


def build_facts(d: date, watchlist: list[dict], settings: dict, deps: Deps,
                trading_days: list[date], now: datetime | None = None) -> dict:
    """`now`: üretim anı (runner verir). BIST dışı serilerde D+1 01:00'dan önce D çubuğu atılır;
    None ise kesme yapılmaz (geriye dönük üretim/testler)."""
    missing: list[str] = []
    errors: list[str] = []

    prev = storage.latest_brief_before(d.isoformat())
    prev_date = prev["date"] if prev else None
    prev_stocks = {s.get("symbol"): s for s in ((prev or {}).get("facts") or {}).get("stocks", [])}
    start, end = news_window(d, trading_days, parse_brief_time(settings.get("BRIEF_TIME")))

    # Piyasa
    quotes: list[dict] = []
    try:
        quotes = market_quotes(d, fetch=deps.market_fetch, now=now)
    except Exception as exc:
        errors.append(_err("Piyasa", exc))
    missing += [f"{q['name']}: veri yok" for q in quotes if q.get("missing")]
    sectors = sorted((q for q in quotes if q["group"] == "sector"), key=_sector_key)
    market = [q for q in quotes if q["group"] != "sector"]

    # Makro
    try:
        macro = deps.evds_fetch(d) or {"items": [], "error": None}
    except Exception as exc:
        macro = {"items": [], "error": _err("EVDS", exc)}
    if macro.get("error"):
        missing.append(str(macro["error"]))
        errors.append(str(macro["error"]))

    # Hisseler (izleme listesi sırasıyla)
    stocks: list[dict] = []
    news_stocks: list[dict] = []
    for w in watchlist:
        sym, mkt = w["symbol"], w.get("market", "bist")
        disp = _display(sym)
        try:
            sf = stock_facts(deps.fetch_bundle(sym, mkt), d, now=now)
            sf["events"] = stock_events(prev_stocks.get(sf["symbol"]) or prev_stocks.get(sym), sf)
            stocks.append(sf)
            news_stocks.append({"symbol": sf["symbol"], "display": sf["display"],
                                "name": sf.get("name") or sf["display"], "is_bist": bool(sf.get("is_bist"))})
        except Exception:
            log.exception("hisse verisi alinamadi: %s", sym)
            stocks.append({"symbol": sym, "display": disp, "missing": True})
            missing.append(f"{disp}: piyasa verisi alınamadı")
            news_stocks.append({"symbol": sym, "display": disp, "name": disp, "is_bist": mkt == "bist"})

    # KAP
    bist_tickers = [_display(w["symbol"]) for w in watchlist if w.get("market", "bist") == "bist"]
    kap: list[dict] = []
    status = {"kap": "skipped", "news": "failed"}
    if not bist_tickers:
        missing.append("izleme listesinde BIST hissesi yok")
    else:
        status["kap"] = "failed"
        try:
            items, errs = deps.kap_fetch(bist_tickers, start, end)
            errors += errs
            status["kap"] = _kap_status(errs, len(items), len(bist_tickers))
            kap = _drop_seen("kap", _merge_kap(items), d)
        except Exception as exc:
            errors.append(_err("KAP", exc))

    # Haber
    news: dict = {"company": [], "general": []}
    try:
        got, errs = deps.news_fetch(news_stocks, start, end)
        errors += errs
        n_items = sum(len(got.get(k) or []) for k in ("company", "general"))
        status["news"] = _source_status(errs, n_items, len(news_stocks) + len(GENERAL_FEEDS))
        news = {k: _drop_seen("news", got.get(k, []), d) for k in ("company", "general")}
    except Exception as exc:
        errors.append(_err("Haber", exc))

    # Temalar (yalnızca BIST)
    themes_out: list[dict] = []
    if bist_tickers:
        try:
            themes_out = _theme_returns(d, deps)
        except Exception as exc:
            errors.append(_err("Tema", exc))

    horizon = (d + timedelta(days=7)).isoformat()
    earnings = [{"symbol": s["symbol"], "date": s["earnings_next"]} for s in stocks
                if s.get("earnings_next") and d.isoformat() <= s["earnings_next"] <= horizon]
    last_brief = date.fromisoformat(prev_date) if prev_date else None

    return {
        "date": d.isoformat(),
        "generated_at": _ist(now).isoformat(timespec="seconds"),
        "prev_date": prev_date,
        "skipped_days": [x.isoformat() for x in skipped_days(d, last_brief, trading_days)],
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "market": market,
        "sectors": sectors,
        "themes": themes_out,
        "macro": macro,
        "ppk_upcoming": upcoming_ppk(d),
        "stocks": stocks,
        "kap": kap,
        "news": news,
        "source_status": status,
        "calendar": {"earnings": earnings},
        "missing": missing,
        "errors": errors,
    }
