from backend.brief.render import fmt_date, fmt_money, fmt_num, fmt_pct, render_html
from backend.brief.writer_rules import write_rules


def _stock(**kw) -> dict:
    s = {"symbol": "THYAO.IS", "display": "THYAO", "name": "Türk Hava Yolları", "is_bist": True, "currency": "TRY",
         "as_of": "2026-12-01", "has_bar_on_d": True, "price": 312.5, "prev_close": 310.0, "change_pct": 0.8,
         "high": 315.0, "low": 309.0, "volume": 1234567.0, "vol_ratio_20": 1.4,
         "ma": {"sma20": 300.0, "sma50": None, "sma200": 250.0, "ema20": None, "ema50": None, "ema200": None},
         "rsi14": 55.5, "macd": 1.2, "macd_signal": 1.0, "macd_hist": 0.2, "atr14": 6.0,
         "dist_high_52w_pct": -5.0, "dist_low_52w_pct": 40.0, "stage": 2, "stage_label": "Evre 2 (yükseliş)",
         "above_avwap_low": True, "earnings_next": "2026-12-04", "events": [],
         "fund": {"period": "2026-09-30", "rev_yoy_pct": 20.0, "q_rev_yoy_pct": None, "ni_yoy_pct": 10.0,
                  "q_ni_yoy_pct": None, "gross_margin_pct": 30.0, "net_margin_pct": 12.0, "pe": 5.5, "pb": 1.1,
                  "ev_ebitda": 4.0, "net_debt_ebitda": 1.5, "is_financial": False, "tms29_note": "TMS29 notu",
                  "as_of_note": "üretim anındaki son durum"}}
    s.update(kw)
    return s


def sample_facts(**kw) -> dict:
    f = {"date": "2026-12-01", "generated_at": "2026-12-01T18:30:00+03:00", "prev_date": "2026-11-30",
         "skipped_days": [], "window": {"start": "2026-11-30T18:30:00+03:00", "end": "2026-12-01T18:30:00+03:00"},
         "market": [{"key": "XU100", "name": "BIST 100", "symbol": "XU100.IS", "group": "bist", "close": 10500.5,
                     "change_pct": 1.2, "volume": None, "as_of": "2026-12-01", "missing": False},
                    {"key": "SPX", "name": "S&P 500", "symbol": "^GSPC", "group": "global", "close": None,
                     "change_pct": None, "volume": None, "as_of": None, "missing": True}],
         "sectors": [{"key": "XBANK", "name": "Bankacılık", "symbol": "XBANK.IS", "group": "sector",
                      "close": 1000.0, "change_pct": -0.8, "volume": None, "as_of": "2026-12-01", "missing": False}],
         "themes": [{"theme": "Havacılık", "ret_1d": 2.0}],
         "macro": {"items": [{"key": "usd", "name": "USD/TRY", "value": 43.1234, "period": "01-12-2026",
                              "as_of": "2026-12-01"}], "error": None},
         "ppk_upcoming": ["2026-12-04"], "stocks": [_stock()], "kap": [],
         "news": {"company": [], "general": []}, "calendar": {"earnings": [{"symbol": "THYAO.IS", "date": "2026-12-04"}]},
         "missing": ["Altın: veri yok"], "errors": ["KAP: Timeout"]}
    f.update(kw)
    return f


def facts_with_kap(title: str, url: str) -> dict:
    kap = {"id": "kap:1", "kind": "kap", "symbols": ["THYAO"], "title": title, "source": "KAP", "url": url,
           "published": "2026-12-01T10:15:00+03:00", "subject": None, "summary_untrusted": "", "related_sources": []}
    return sample_facts(kap=[kap])


def rules_text() -> dict:
    return write_rules(sample_facts())


def ai_text() -> dict:
    return {"writer": "ai", "model": "gemini-x", "notes": ["not <b>1</b>"],
            "sections": {"market": [{"text": "Piyasa <i>yorum</i>", "sources": []}], "macro": [], "sectors": [],
                         "kap_news": [], "watch_out": [], "tomorrow": [], "overview": []},
            "stocks": {"THYAO.IS": [{"text": "Hisse yorumu", "sources": []}]},
            "kap_summaries": {"kap:1": {"summary": "Özet <x>", "topic": "temettü", "importance": "yüksek"}}}


def test_turkish_number_formats():
    assert fmt_num(1234.5) == "1.234,50" and fmt_pct(1.2) == "+%1,20" and fmt_pct(-0.8) == "-%0,80"
    assert fmt_date("2026-12-01") == "01.12.2026" and fmt_money(312.5, "TRY") == "312,50 ₺"
    assert fmt_num(None) == "veri yok"
    assert fmt_money(312.5, "USD") == "$312,50" and fmt_money(312.5, "EUR") == "312,50 EUR"
    assert fmt_pct(0) == "%0,00" and fmt_pct(None) == "veri yok" and fmt_money(None, "TRY") == "veri yok"


def test_render_escapes_untrusted_and_blocks_js_urls():
    html_out = render_html(facts_with_kap(title="<script>x</script>", url="javascript:alert(1)"), rules_text())
    assert "<script>x" not in html_out and "javascript:" not in html_out
    assert "&lt;script&gt;x" in html_out
    ok = render_html(facts_with_kap(title="t", url="HTTPS://kap.org.tr/a?x=1&y=2"), rules_text())
    assert 'target="_blank" rel="noopener noreferrer"' in ok and "x=1&amp;y=2" in ok
    assert "01.12.2026 10:15" in ok


def test_render_has_all_sections_disclaimer_and_no_scores():
    h = render_html(sample_facts(), rules_text())
    for title in ("Genel piyasa", "Makro", "Sektörler", "KAP ve haberler", "Hisseler", "Dikkat", "Yarın",
                  "Genel değerlendirme"):
        assert title in h
    assert "yatırım tavsiyesi değildir" in h and "Puan" not in h
    assert h.startswith('<article class="brief">') and "Otomatik özet" in h and "Kural tabanlı" in h
    assert 'data-symbol="THYAO.IS" class="brief-sym"' in h and "312,50 ₺" in h and "veri yok" in h
    assert "Teknik notlar" in h and "<script" not in h.lower()


def test_render_marks_ai_block_and_skipped_days():
    h = render_html(sample_facts(skipped_days=["2026-11-27"]), ai_text())
    assert "AI yorumu" in h and "27.11.2026" in h and "Gemini gemini-x" in h
    assert "Piyasa &lt;i&gt;yorum" in h and "not &lt;b&gt;1" in h


def test_ai_empty_section_has_no_note_and_kap_summary_escaped():
    f = facts_with_kap("Başlık", "https://x.org")
    h = render_html(f, ai_text())
    assert "Özet &lt;x&gt;" in h and "yüksek" in h and "temettü" in h
    assert h.count("AI yorumu") == 3  # market + hisse + KAP özeti


def _section_html(h: str, title: str) -> str:
    start = h.index(f"<section><h2>{title}</h2>")
    return h[start:h.index("</section>", start)]


def test_macro_always_says_no_expectations():
    for facts in (sample_facts(), sample_facts(macro={"items": [], "error": "EVDS anahtarı tanımlı değil"}),
                  sample_facts(macro={"items": [], "error": None})):
        assert "<p>Beklenti verisi yok.</p>" in _section_html(render_html(facts, write_rules(facts)), "Makro")


def test_failed_sources_are_not_shown_as_nothing_new():
    f = sample_facts(source_status={"kap": "failed", "news": "failed"})
    sec = _section_html(render_html(f, {}), "KAP ve haberler")  # yazar metni olmadan: render'in kendisi
    assert "<p>KAP verisi alınamadı (bkz. teknik notlar).</p>" in sec
    assert "<p>Haber verisi alınamadı (bkz. teknik notlar).</p>" in sec
    assert "Yeni bildirim yok" not in sec and "Yeni haber yok" not in sec


def test_partial_sources_show_items_and_note():
    f = facts_with_kap("Başlık", "https://x.org")
    f["source_status"] = {"kap": "partial", "news": "partial"}
    sec = _section_html(render_html(f, write_rules(f)), "KAP ve haberler")
    assert "Başlık" in sec and "Yeni haber yok." in sec
    assert sec.count("Bazı kaynaklar alınamadı (bkz. teknik notlar).") == 2  # KAP + haber


def test_ok_or_unknown_source_status_keeps_nothing_new_text():
    for f in (sample_facts(), sample_facts(source_status={"kap": "ok", "news": "ok"})):
        sec = _section_html(render_html(f, {}), "KAP ve haberler")
        assert "<p>Yeni bildirim yok.</p>" in sec and "alınamadı" not in sec


def test_missing_stock_and_news_related():
    f = sample_facts(stocks=[{"symbol": "ASELS.IS", "display": "ASELS", "missing": True}],
                     news={"company": [{"id": "news:a", "kind": "news", "symbols": [], "title": "H", "source": "S",
                                        "url": "ftp://x", "published": None, "related_sources": ["A", "B<"]}],
                           "general": []})
    h = render_html(f, write_rules(f))
    assert "ASELS" in h and "Ayrıca: A, B&lt;" in h and 'href="ftp' not in h
