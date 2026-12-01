"""Kural tabanlı brif yazarı: olgu paketinden deterministik BriefText üretir (AI yazarın yedeği)."""
from __future__ import annotations

from backend.brief.render import KAP_FAILED, NEWS_FAILED

SECTION_KEYS = ("market", "macro", "sectors", "kap_news", "watch_out", "tomorrow", "overview")
WATCH_KINDS = {"unusual_volume", "stage_change", "price_cross_sma200_down"}
# Genel bakış önceliği: küçük sayı önce.
_PRIORITY = {"new_financials": 0, "stage_change": 1, "price_cross_sma200_up": 2, "price_cross_sma200_down": 2,
             "rsi_cross_70_up": 3, "rsi_cross_70_down": 3, "rsi_cross_30_up": 3, "rsi_cross_30_down": 3,
             "macd_cross_up": 3, "macd_cross_down": 3}
_DEFAULT_PRIORITY = 4
OVERVIEW_MAX = 5
SECTOR_MAX = 2  # her yönde en çok kaç sektör adı yazılır


def _num(v: float, decimals: int = 2) -> str:
    """Türkçe biçim; işaret korunur (-4,50)."""
    s = f"{v:,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(v: float | None) -> str:
    if v is None:
        return "veri yok"
    sign = "+" if v > 0 else "-" if v < 0 else ""
    return f"{sign}%{_num(abs(v))}"


def _date_tr(iso: str) -> str:
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{d}.{m}.{y}"
    except ValueError:
        return str(iso)


def _para(text: str, sources: list[str]) -> dict:
    return {"text": text, "sources": sources}


def _movers(quotes: list[dict]) -> list[dict]:
    return [q for q in quotes if not q.get("missing") and q.get("change_pct") is not None]


def _market(facts: dict) -> list[dict]:
    out: list[dict] = []
    quotes = facts.get("market") or []
    for q in quotes:
        if q.get("group") == "bist" and q.get("key"):
            if q.get("missing") or q.get("change_pct") is None:
                out.append(_para(f"{q.get('name', q['key'])}: veri yok.", [f"mkt:{q['key']}"]))
            else:
                out.append(_para(f"{q.get('name', q['key'])} günü {_pct(q['change_pct'])} ile tamamladı.",
                                 [f"mkt:{q['key']}"]))
    glob = sorted(_movers([q for q in quotes if q.get("group") == "global" and q.get("key")]),
                  key=lambda q: -q["change_pct"])
    if glob:
        top = [q for q in glob[:2] if q["change_pct"] > 0]
        bot = [q for q in glob[::-1][:2] if q["change_pct"] < 0]
        if top:
            out.append(_para("Küresel tarafta en çok yükselenler: "
                             + ", ".join(f"{q['name']} ({_pct(q['change_pct'])})" for q in top) + ".",
                             [f"mkt:{q['key']}" for q in top]))
        if bot:
            out.append(_para("Küresel tarafta en çok düşenler: "
                             + ", ".join(f"{q['name']} ({_pct(q['change_pct'])})" for q in bot) + ".",
                             [f"mkt:{q['key']}" for q in bot]))
    if not out:
        out.append(_para("Piyasa verisi alınamadı (veri yok).", ["mkt:market"]))
    return out


def _sector_para(label: str, qs: list[dict]) -> dict:
    if not qs:
        return _para(f"{label} sektör yok.", ["mkt:sectors"])
    return _para(f"{label} sektörler: " + ", ".join(f"{q['name']} ({_pct(q['change_pct'])})" for q in qs) + ".",
                 [f"mkt:{q['key']}" for q in qs])


def _sectors(facts: dict) -> list[dict]:
    """İşarete göre ayrılır: yükselen (>0) ve düşen (<0) listeleri çakışmaz; değişimsizler ikisine de girmez."""
    ok = sorted(_movers([q for q in facts.get("sectors") or [] if q.get("key")]), key=lambda q: -q["change_pct"])
    if not ok:
        return [_para("Sektör verisi yok.", ["mkt:sectors"])]
    up = [q for q in ok if q["change_pct"] > 0][:SECTOR_MAX]
    down = [q for q in ok[::-1] if q["change_pct"] < 0][:SECTOR_MAX]
    return [_sector_para("Yükselen", up), _sector_para("Düşen", down)]


def _macro(facts: dict) -> list[dict]:
    macro = facts.get("macro") or {}
    out = []
    for it in macro.get("items") or []:
        if it.get("value") is None:
            continue
        per = f" ({_date_tr(it['as_of'])})" if it.get("as_of") else ""
        out.append(_para(f"{it.get('name', it.get('key', 'Makro'))}: {_num(it['value'])}{per}.",
                         [f"macro:{it.get('key', 'unknown')}"]))
    if macro.get("error"):
        out.append(_para(f"Makro veri alınamadı: {macro['error']}.", ["macro:error"]))
    if not out:
        out.append(_para("Makro veri yok.", ["macro:error"]))
    return out


def _kap_news(facts: dict) -> list[dict]:
    kap = facts.get("kap") or []
    news = facts.get("news") or {}
    items = (news.get("company") or []) + (news.get("general") or [])
    status = facts.get("source_status") or {}  # eski briflerde yok: "ok" sayılır
    ids = [i["id"] for i in kap + items if i.get("id")]
    kap_failed = not kap and status.get("kap") == "failed"
    news_failed = not items and status.get("news") == "failed"
    out = []
    if kap_failed:
        out.append(_para(KAP_FAILED, ["kap:none"]))
    if news_failed:
        out.append(_para(NEWS_FAILED, ["kap:none"]))
    counts = ([] if kap_failed else [f"{len(kap)} yeni KAP bildirimi"]) + ([] if news_failed else [f"{len(items)} haber"])
    if ids:
        out.append(_para(" ve ".join(counts) + " var; ayrıntılar aşağıdaki listelerde.", ids))
    elif not out:
        out.append(_para("Yeni KAP bildirimi ya da haber yok.", ["kap:none"]))
    elif counts:
        out.append(_para("Yeni haber yok." if kap_failed else "Yeni KAP bildirimi yok.", ["kap:none"]))
    partial = [label for key, label in (("kap", "KAP"), ("news", "haber")) if status.get(key) == "partial"]
    if partial:
        out.append(_para(f"Bazı {' ve '.join(partial)} kaynakları alınamadı (bkz. teknik notlar).", ["kap:none"]))
    return out


def _stock_paras(s: dict) -> list[dict]:
    src = [f"stock:{s['symbol']}"]
    if s.get("missing"):
        return [_para("Bu hisse için piyasa verisi alınamadı.", src)]
    events = s.get("events") or []
    paras = [_para(e["text"], src) for e in events if e.get("text")] or [_para("Belirgin teknik değişim yok.", src)]
    if not any(e.get("kind") == "new_financials" for e in events):
        paras.append(_para("Yeni finansal açıklama yok.", src))
    return paras


def _events(facts: dict):
    for s in facts.get("stocks") or []:
        if s.get("missing") or not s.get("symbol"):
            continue
        for e in s.get("events") or []:
            if e.get("text"):
                yield s, e


def _watch_out(facts: dict) -> list[dict]:
    out = [_para(f"{s.get('display', s['symbol'])}: {e['text']}", [f"stock:{s['symbol']}"])
           for s, e in _events(facts) if e.get("kind") in WATCH_KINDS]
    return out or [_para("Öne çıkan bir risk işareti yok.", ["stock:watchlist"])]


def _tomorrow(facts: dict) -> list[dict]:
    out = [_para(f"Yaklaşan PPK karar günü: {_date_tr(d)}.", ["cal:ppk"]) for d in facts.get("ppk_upcoming") or []]
    for e in (facts.get("calendar") or {}).get("earnings") or []:
        sym = e.get("symbol")
        if sym and e.get("date"):
            out.append(_para(f"{sym.removesuffix('.IS')} bilanço tarihi: {_date_tr(e['date'])}.", ["cal:earnings"]))
    return out or [_para("Takvimde kayıtlı gelişme yok.", ["cal:earnings"])]


def _overview(facts: dict) -> list[dict]:
    ranked = sorted(_events(facts), key=lambda se: _PRIORITY.get(se[1].get("kind"), _DEFAULT_PRIORITY))
    out = [_para(f"{s.get('display', s['symbol'])}: {e['text']}", [f"stock:{s['symbol']}"])
           for s, e in ranked[:OVERVIEW_MAX]]
    return out or [_para("Bugün öne çıkan belirgin bir gelişme yok.", ["stock:watchlist"])]


def write_rules(facts: dict, reason: str | None = None) -> dict:
    facts = facts or {}
    notes = [f"AI yazımı kullanılamadı ({reason}); kural tabanlı rapor."] if reason else []
    return {
        "writer": "rules",
        "model": None,
        "notes": notes,
        "sections": {
            "market": _market(facts),
            "macro": _macro(facts),
            "sectors": _sectors(facts),
            "kap_news": _kap_news(facts),
            "watch_out": _watch_out(facts),
            "tomorrow": _tomorrow(facts),
            "overview": _overview(facts),
        },
        "stocks": {s["symbol"]: _stock_paras(s) for s in facts.get("stocks") or [] if s.get("symbol")},
        "kap_summaries": {},
    }
