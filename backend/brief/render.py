"""Brifi güvenli HTML'e çevirir: rakam tabloları olgulardan, yorumlar yazardan; her dış metin kaçırılır."""
from __future__ import annotations

import html
from datetime import datetime

NA = "veri yok"
DISCLAIMER = "Bu rapor yatırım tavsiyesi değildir."
NO_EXPECTATIONS = "Beklenti verisi yok."
KAP_FAILED = "KAP verisi alınamadı (bkz. teknik notlar)."
NEWS_FAILED = "Haber verisi alınamadı (bkz. teknik notlar)."
PARTIAL_SOURCES = "Bazı kaynaklar alınamadı (bkz. teknik notlar)."


def fmt_num(x: float | None, nd: int = 2) -> str:
    if x is None:
        return NA
    s = f"{x:,.{nd}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_pct(x: float | None) -> str:
    if x is None:
        return NA
    sign = "+" if x > 0 else "-" if x < 0 else ""
    return f"{sign}%{fmt_num(abs(x))}"


def fmt_date(iso: str | None) -> str:
    if not iso:
        return NA
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{d}.{m}.{y}"
    except ValueError:
        return str(iso)


def fmt_dt(iso: str | None) -> str:
    if not iso:
        return NA
    try:
        return datetime.fromisoformat(iso).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return str(iso)


def fmt_money(x: float | None, currency: str | None) -> str:
    if x is None:
        return NA
    cur = (currency or "TRY").upper()
    if cur == "TRY":
        return f"{fmt_num(x)} ₺"
    if cur == "USD":
        return f"${fmt_num(x)}"
    return f"{fmt_num(x)} {cur}"


def _e(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _link(url, label_html: str) -> str:
    u = str(url or "").strip()
    if u.lower().startswith(("http://", "https://")):
        return f'<a href="{_e(u)}" target="_blank" rel="noopener noreferrer">{label_html}</a>'
    return label_html


def _sym(symbol: str, display: str | None = None) -> str:
    disp = display or str(symbol).removesuffix(".IS")
    return f'<a href="#" data-symbol="{_e(symbol)}" class="brief-sym">{_e(disp)}</a>'


def _table(headers: list[str], rows: list[list[str]]) -> str:
    """Hücreler hazır (zaten kaçırılmış) HTML'dir."""
    if not rows:
        return ""
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _kv_table(rows: list[tuple[str, str]]) -> str:
    return _table(["Olgu", "Değer"], [[_e(k), _e(v)] for k, v in rows])


def _note(text: dict, paras: list[dict] | None) -> str:
    paras = [p for p in paras or [] if p.get("text")]
    if not paras:
        return ""
    title = "AI yorumu" if text.get("writer") == "ai" else "Otomatik özet"
    return (f'<div class="ai-note"><strong>{title}</strong>'
            + "".join(f"<p>{_e(p['text'])}</p>" for p in paras) + "</div>")


def _section(title: str, body: str) -> str:
    return f"<section><h2>{_e(title)}</h2>{body}</section>"


_QUOTE_HEAD = ["Gösterge", "Kapanış", "Günlük değişim", "Tarih"]


def _quote_rows(quotes: list[dict]) -> list[list[str]]:
    return [[_e(q.get("name") or q.get("key")), _e(fmt_num(q.get("close"))),
             _e(fmt_pct(q.get("change_pct"))), _e(fmt_date(q.get("as_of")))] for q in quotes]


def _market(facts: dict, text: dict) -> str:
    body = _table(_QUOTE_HEAD, _quote_rows(facts.get("market") or []))
    return _section("Genel piyasa", body + _note(text, text["sections"].get("market")))


def _macro(facts: dict, text: dict) -> str:
    macro = facts.get("macro") or {}
    rows = [[_e(i.get("name") or i.get("key")), _e(fmt_num(i.get("value"), 4)), _e(fmt_date(i.get("as_of")))]
            for i in macro.get("items") or []]
    body = _table(["Gösterge", "Değer", "Tarih"], rows)
    if macro.get("error"):
        body += f"<p>Makro veri notu: {_e(macro['error'])}</p>"
    if not rows and not macro.get("error"):
        body += f"<p>{NA}</p>"
    body += f"<p>{NO_EXPECTATIONS}</p>"  # beklenti/konsensüs kaynağı yok
    return _section("Makro", body + _note(text, text["sections"].get("macro")))


def _sectors(facts: dict, text: dict) -> str:
    body = _table(_QUOTE_HEAD, _quote_rows(facts.get("sectors") or []))
    body += _table(["Tema", "Günlük getiri (ortalama)"],
                   [[_e(t.get("theme")), _e(fmt_pct(t.get("ret_1d")))] for t in facts.get("themes") or []])
    if not body:
        body = f"<p>{NA}</p>"
    return _section("Sektörler", body + _note(text, text["sections"].get("sectors")))


def _kap_item(it: dict, text: dict) -> str:
    syms = ", ".join(_e(s) for s in it.get("symbols") or [])
    li = (f"<li>{_link(it.get('url'), _e(it.get('title')))} "
          f"<small>{syms} {_e(fmt_dt(it.get('published')))}</small>")
    summ = (text.get("kap_summaries") or {}).get(it.get("id"))
    if summ:
        li += _note(text, [{"text": f"{summ.get('summary', '')} (konu: {summ.get('topic', '')}; "
                                    f"önem: {summ.get('importance', '')})"}])
    return li + "</li>"


def _news_item(it: dict) -> str:
    li = (f"<li>{_link(it.get('url'), _e(it.get('title')))} "
          f"<small>{_e(it.get('source'))} {_e(fmt_dt(it.get('published')))}</small>")
    rel = it.get("related_sources") or []
    if rel:
        li += f" <small>Ayrıca: {', '.join(_e(r) for r in rel)}</small>"
    return li + "</li>"


def _partial_note(status: str | None) -> str:
    return f"<p><small>{PARTIAL_SOURCES}</small></p>" if status == "partial" else ""


def _kap_news(facts: dict, text: dict) -> str:
    news = facts.get("news") or {}
    kap = facts.get("kap") or []
    status = facts.get("source_status") or {}  # eski briflerde yok: "ok" sayılır
    body = "<h3>KAP bildirimleri</h3>"
    if kap:
        body += "<ul>" + "".join(_kap_item(i, text) for i in kap) + "</ul>"
    else:
        body += f"<p>{KAP_FAILED if status.get('kap') == 'failed' else 'Yeni bildirim yok.'}</p>"
    body += _partial_note(status.get("kap"))
    lists = [(label, news.get(key) or []) for label, key in (("Şirket haberleri", "company"),
                                                            ("Genel haberler", "general"))]
    if status.get("news") == "failed" and not any(items for _, items in lists):
        body += f"<h3>Haberler</h3><p>{NEWS_FAILED}</p>"
    else:
        for label, items in lists:
            body += f"<h3>{label}</h3>"
            body += "<ul>" + "".join(_news_item(i) for i in items) + "</ul>" if items else "<p>Yeni haber yok.</p>"
        body += _partial_note(status.get("news"))
    return _section("KAP ve haberler", body + _note(text, text["sections"].get("kap_news")))


def _stock_rows(s: dict) -> list[tuple[str, str]]:
    cur = s.get("currency")
    ma = s.get("ma") or {}
    avwap = s.get("above_avwap_low")
    rows = [
        ("Fiyat", fmt_money(s.get("price"), cur)),
        ("Önceki kapanış", fmt_money(s.get("prev_close"), cur)),
        ("Günlük değişim", fmt_pct(s.get("change_pct"))),
        ("Gün yüksek / düşük", f"{fmt_money(s.get('high'), cur)} / {fmt_money(s.get('low'), cur)}"),
        ("Hacim", fmt_num(s.get("volume"), 0)),
        ("Hacim / 20g ort.", fmt_num(s.get("vol_ratio_20"))),
        ("SMA 20 / 50 / 200", " / ".join(fmt_num(ma.get(k)) for k in ("sma20", "sma50", "sma200"))),
        ("EMA 20 / 50 / 200", " / ".join(fmt_num(ma.get(k)) for k in ("ema20", "ema50", "ema200"))),
        ("RSI(14)", fmt_num(s.get("rsi14"))),
        ("MACD / sinyal / fark", " / ".join(fmt_num(s.get(k)) for k in ("macd", "macd_signal", "macd_hist"))),
        ("ATR(14)", fmt_num(s.get("atr14"))),
        ("52 hafta zirveye uzaklık", fmt_pct(s.get("dist_high_52w_pct"))),
        ("52 hafta dibe uzaklık", fmt_pct(s.get("dist_low_52w_pct"))),
        ("Weinstein evresi", s.get("stage_label") or NA),
        ("Dip noktası AVWAP üzerinde", NA if avwap is None else ("evet" if avwap else "hayır")),
        ("Veri tarihi", fmt_date(s.get("as_of"))),
    ]
    if s.get("earnings_next"):
        rows.append(("Sonraki bilanço", fmt_date(s["earnings_next"])))
    return rows


def _fund_rows(f: dict) -> list[tuple[str, str]]:
    return [("Dönem", fmt_date(f.get("period"))), ("Gelir YoY", fmt_pct(f.get("rev_yoy_pct"))),
            ("Çeyrek gelir YoY", fmt_pct(f.get("q_rev_yoy_pct"))), ("Net kâr YoY", fmt_pct(f.get("ni_yoy_pct"))),
            ("Çeyrek net kâr YoY", fmt_pct(f.get("q_ni_yoy_pct"))),
            ("Brüt marj", fmt_pct(f.get("gross_margin_pct"))), ("Net marj", fmt_pct(f.get("net_margin_pct"))),
            ("F/K", fmt_num(f.get("pe"))), ("PD/DD", fmt_num(f.get("pb"))),
            ("FD/FAVÖK", fmt_num(f.get("ev_ebitda"))), ("Net borç/FAVÖK", fmt_num(f.get("net_debt_ebitda")))]


def _stock_block(s: dict, text: dict) -> str:
    head = f"<h3>{_sym(s.get('symbol', ''), s.get('display'))}"
    if s.get("name"):
        head += f" <small>{_e(s['name'])}</small>"
    head += "</h3>"
    if s.get("missing"):
        body = f"<p>Piyasa verisi alınamadı ({NA}).</p>"
    else:
        body = _kv_table(_stock_rows(s))
        f = s.get("fund")
        if f:
            body += "<h4>Temel veriler</h4>" + _kv_table(_fund_rows(f))
            for k in ("tms29_note", "as_of_note"):
                if f.get(k):
                    body += f"<p><small>{_e(f[k])}</small></p>"
        else:
            body += f"<p>Temel veriler: {NA}</p>"
        ev = [e for e in s.get("events") or [] if e.get("text")]
        if ev:
            body += "<ul>" + "".join(f"<li>{_e(e['text'])}</li>" for e in ev) + "</ul>"
    note = _note(text, (text.get("stocks") or {}).get(s.get("symbol")))
    return f'<div class="stock">{head}{body}{note}</div>'


def _stocks(facts: dict, text: dict) -> str:
    blocks = "".join(_stock_block(s, text) for s in facts.get("stocks") or [])
    return _section("Hisseler", blocks or f"<p>{NA}</p>")


def _tomorrow(facts: dict, text: dict) -> str:
    items = [f"<li>PPK karar günü: {_e(fmt_date(d))}</li>" for d in facts.get("ppk_upcoming") or []]
    for e in (facts.get("calendar") or {}).get("earnings") or []:
        if e.get("symbol"):
            items.append(f"<li>{_sym(e['symbol'])} bilanço tarihi: {_e(fmt_date(e.get('date')))}</li>")
    body = "<ul>" + "".join(items) + "</ul>" if items else "<p>Takvimde kayıtlı gelişme yok.</p>"
    return _section("Yarın ve önümüzdeki günler", body + _note(text, text["sections"].get("tomorrow")))


def _footer(facts: dict, text: dict) -> str:
    quote_dates = sorted({q["as_of"] for q in (facts.get("market") or []) + (facts.get("sectors") or [])
                          if q.get("as_of")})
    win = facts.get("window") or {}
    parts = [f"<p>Üretim zamanı: {_e(fmt_dt(facts.get('generated_at')))}. Haber penceresi: "
             f"{_e(fmt_dt(win.get('start')))} - {_e(fmt_dt(win.get('end')))}. "
             f"Kotasyon tarihleri: {_e(', '.join(fmt_date(d) for d in quote_dates) or NA)}.</p>",
             "<p>Kaynaklar: Yahoo Finance, KAP, TCMB EVDS, haber akışları.</p>"]
    for title, key in (("Eksik veriler", "missing"), ("Teknik notlar", "errors")):
        if facts.get(key):
            parts.append(f"<h3>{title}</h3><ul>" + "".join(f"<li>{_e(m)}</li>" for m in facts[key]) + "</ul>")
    if text.get("notes"):
        parts.append("<h3>Yazar notları</h3><ul>" + "".join(f"<li>{_e(n)}</li>" for n in text["notes"]) + "</ul>")
    writer = f"Gemini {text.get('model') or ''}".strip() if text.get("writer") == "ai" else "Kural tabanlı"
    parts.append(f"<p>Yazar: {_e(writer)}</p><p><strong>{DISCLAIMER}</strong></p>")
    return "<footer>" + "".join(parts) + "</footer>"


def render_html(facts: dict, text: dict) -> str:
    facts = facts or {}
    text = dict(text or {})
    text["sections"] = text.get("sections") or {}
    head = f"<h1>Günlük Brif - {_e(fmt_date(facts.get('date')))}</h1>"
    skipped = facts.get("skipped_days") or []
    if skipped:
        head += ('<p class="warn">Uyarı: şu işlem günleri için brif üretilmemişti: '
                 + ", ".join(_e(fmt_date(d)) for d in skipped) + ".</p>")
    watch = _section("Dikkat edilecekler", _note(text, text["sections"].get("watch_out")) or "<p>-</p>")
    overview = _section("Genel değerlendirme", _note(text, text["sections"].get("overview")) or "<p>-</p>")
    return ('<article class="brief">' + head + _market(facts, text) + _macro(facts, text) + _sectors(facts, text)
            + _kap_news(facts, text) + _stocks(facts, text) + watch + _tomorrow(facts, text) + overview
            + _footer(facts, text) + "</article>")
