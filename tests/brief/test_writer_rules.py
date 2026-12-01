from backend.brief.writer_rules import write_rules

SECTIONS = {"market", "macro", "sectors", "kap_news", "watch_out", "tomorrow", "overview"}


def empty_facts() -> dict:
    return {"date": "2026-12-01", "market": [], "sectors": [], "themes": [], "macro": {"items": [], "error": None},
            "ppk_upcoming": [], "stocks": [], "kap": [], "news": {"company": [], "general": []},
            "calendar": {"earnings": []}, "missing": [], "errors": [], "skipped_days": []}


def _stock(events, symbol="THYAO.IS") -> dict:
    return {"symbol": symbol, "display": symbol.replace(".IS", ""), "events": events}


def _ev(kind, text=None):
    return {"kind": kind, "text": text or {"new_financials": "Yeni finansal dönem verisi geldi.",
                                           "macd_cross_up": "MACD sinyal çizgisini yukarı kesti."}.get(kind, kind),
            "data": {}}


def facts_with_stock(events) -> dict:
    f = empty_facts()
    f["stocks"] = [_stock(events)]
    return f


def facts_with_events(kinds) -> dict:
    return facts_with_stock([_ev(k) for k in kinds])


def _all_paras(bt):
    for ps in bt["sections"].values():
        yield from ps
    for ps in bt["stocks"].values():
        yield from ps


def test_rules_all_sections_present_even_with_empty_facts():
    bt = write_rules(empty_facts())
    assert set(bt["sections"]) == SECTIONS
    assert bt["writer"] == "rules" and bt["model"] is None and bt["kap_summaries"] == {}
    assert all(p["sources"] for p in _all_paras(bt))
    assert bt["sections"]["tomorrow"][0]["text"] == "Takvimde kayıtlı gelişme yok."


def test_rules_survives_missing_keys():
    bt = write_rules({})
    assert set(bt["sections"]) == SECTIONS


def test_rules_stock_without_events():
    bt = write_rules(facts_with_stock(events=[]))
    paras = bt["stocks"]["THYAO.IS"]
    assert paras[0]["text"] == "Belirgin teknik değişim yok."
    assert paras[1]["text"] == "Yeni finansal açıklama yok."
    assert paras[0]["sources"] == ["stock:THYAO.IS"]


def test_rules_stock_with_events_and_financials():
    bt = write_rules(facts_with_events(["macd_cross_up", "new_financials"]))
    texts = [p["text"] for p in bt["stocks"]["THYAO.IS"]]
    assert texts == ["MACD sinyal çizgisini yukarı kesti.", "Yeni finansal dönem verisi geldi."]


def test_rules_missing_stock():
    f = empty_facts()
    f["stocks"] = [{"symbol": "AAA.IS", "display": "AAA", "missing": True}]
    paras = write_rules(f)["stocks"]["AAA.IS"]
    assert paras == [{"text": "Bu hisse için piyasa verisi alınamadı.", "sources": ["stock:AAA.IS"]}]


def test_rules_reason_note():
    assert "429" in write_rules(empty_facts(), reason="429")["notes"][0]
    assert write_rules(empty_facts())["notes"] == []


def test_rules_overview_prioritizes_new_financials():
    bt = write_rules(facts_with_events(["macd_cross_up", "new_financials"]))
    assert "finansal" in bt["sections"]["overview"][0]["text"].lower()


def test_rules_overview_max_five():
    f = facts_with_events(["macd_cross_up"] * 9)
    assert len(write_rules(f)["sections"]["overview"]) == 5


def test_rules_watch_out_and_tomorrow():
    f = facts_with_events(["unusual_volume", "macd_cross_up", "price_cross_sma200_down"])
    f["ppk_upcoming"] = ["2026-12-10"]
    f["calendar"]["earnings"] = [{"symbol": "THYAO.IS", "date": "2026-12-03"}]
    bt = write_rules(f)
    assert len(bt["sections"]["watch_out"]) == 2
    tom = bt["sections"]["tomorrow"]
    assert any("10.12.2026" in p["text"] and p["sources"] == ["cal:ppk"] for p in tom)
    assert any("03.12.2026" in p["text"] and p["sources"] == ["cal:earnings"] for p in tom)


def test_rules_market_sectors_macro_kap():
    f = empty_facts()
    q = lambda k, n, g, c, **kw: {"key": k, "name": n, "group": g, "change_pct": c, "missing": c is None, **kw}
    f["market"] = [q("XU100", "BIST 100", "bist", 1.2), q("SPX", "S&P 500", "global", 0.5),
                   q("GOLD", "Altın", "global", -1.5), q("BTC", "Bitcoin", "global", None),
                   q("OIL", "Petrol", "global", 2.0)]
    f["sectors"] = [q("A", "Bankacılık", "sector", 2.0), q("B", "Enerji", "sector", 0.1),
                    q("C", "Ulaşım", "sector", -1.0), q("D", "Gıda", "sector", None)]
    f["macro"] = {"items": [{"key": "USDTRY_ALIS", "name": "USD/TRY", "value": 34.5, "period": "01-12-2026"}],
                  "error": None}
    f["kap"] = [{"id": "kap:1"}, {"id": "kap:2"}]
    f["news"] = {"company": [{"id": "news:a"}], "general": []}
    bt = write_rules(f)
    mk = bt["sections"]["market"]
    assert "+%1,20" in mk[0]["text"] and mk[0]["sources"] == ["mkt:XU100"]
    assert any("Petrol" in p["text"] for p in mk) and any("Altın" in p["text"] for p in mk)
    assert "Bankacılık" in bt["sections"]["sectors"][0]["text"]
    assert "34,50" in bt["sections"]["macro"][0]["text"]
    kn = bt["sections"]["kap_news"][0]
    assert "2" in kn["text"] and "1" in kn["text"] and kn["sources"]


def _sector(k, n, c):
    return {"key": k, "name": n, "group": "sector", "change_pct": c, "missing": False}


def test_rules_sectors_all_negative_are_not_called_strong():
    f = empty_facts()
    f["sectors"] = [_sector("XBANK", "BIST Bankacılık", -0.5), _sector("XUSIN", "BIST Sınai", -1.2)]
    texts = [p["text"] for p in write_rules(f)["sections"]["sectors"]]
    assert texts == ["Yükselen sektör yok.", "Düşen sektörler: BIST Sınai (-%1,20), BIST Bankacılık (-%0,50)."]


def test_rules_sectors_split_by_sign_without_overlap():
    f = empty_facts()
    f["sectors"] = [_sector("XBANK", "BIST Bankacılık", 1.5), _sector("XUSIN", "BIST Sınai", -0.3)]
    ps = write_rules(f)["sections"]["sectors"]
    assert ps == [{"text": "Yükselen sektörler: BIST Bankacılık (+%1,50).", "sources": ["mkt:XBANK"]},
                  {"text": "Düşen sektörler: BIST Sınai (-%0,30).", "sources": ["mkt:XUSIN"]}]
    f["sectors"] = [_sector("XBANK", "BIST Bankacılık", 1.5), _sector("XUSIN", "BIST Sınai", 0.4)]
    texts = [p["text"] for p in write_rules(f)["sections"]["sectors"]]
    assert texts == ["Yükselen sektörler: BIST Bankacılık (+%1,50), BIST Sınai (+%0,40).", "Düşen sektör yok."]


def test_rules_macro_keeps_negative_sign():
    f = empty_facts()
    f["macro"] = {"items": [{"key": "CARI", "name": "Cari denge", "value": -4.5, "as_of": "2026-10-01"}],
                  "error": None}
    assert write_rules(f)["sections"]["macro"][0]["text"] == "Cari denge: -4,50 (01.10.2026)."


def _kap_news_texts(f) -> list[str]:
    return [p["text"] for p in write_rules(f)["sections"]["kap_news"]]


def test_rules_kap_news_failed_sources():
    f = empty_facts()
    f["source_status"] = {"kap": "failed", "news": "failed"}
    assert _kap_news_texts(f) == ["KAP verisi alınamadı (bkz. teknik notlar).",
                                  "Haber verisi alınamadı (bkz. teknik notlar)."]
    f["source_status"] = {"kap": "failed", "news": "ok"}
    assert _kap_news_texts(f) == ["KAP verisi alınamadı (bkz. teknik notlar).", "Yeni haber yok."]
    f["news"] = {"company": [{"id": "news:a"}], "general": []}
    assert _kap_news_texts(f) == ["KAP verisi alınamadı (bkz. teknik notlar).",
                                  "1 haber var; ayrıntılar aşağıdaki listelerde."]
    f = empty_facts()
    f["source_status"] = {"kap": "ok", "news": "failed"}
    assert _kap_news_texts(f) == ["Haber verisi alınamadı (bkz. teknik notlar).", "Yeni KAP bildirimi yok."]


def test_rules_kap_news_partial_and_ok():
    f = empty_facts()
    f["kap"] = [{"id": "kap:1"}]
    f["source_status"] = {"kap": "partial", "news": "ok"}
    assert _kap_news_texts(f) == ["1 yeni KAP bildirimi ve 0 haber var; ayrıntılar aşağıdaki listelerde.",
                                  "Bazı KAP kaynakları alınamadı (bkz. teknik notlar)."]
    f["source_status"] = {"kap": "ok", "news": "ok"}
    assert _kap_news_texts(f) == ["1 yeni KAP bildirimi ve 0 haber var; ayrıntılar aşağıdaki listelerde."]
    assert _kap_news_texts(empty_facts()) == ["Yeni KAP bildirimi ya da haber yok."]


def test_rules_macro_error_and_no_score_words():
    f = empty_facts()
    f["macro"] = {"items": [], "error": "EVDS anahtarı tanımlı değil"}
    bt = write_rules(f)
    assert "EVDS anahtarı tanımlı değil" in bt["sections"]["macro"][0]["text"]
    blob = str(bt).lower()
    assert not any(w in blob for w in ("score", "skor", "puan", "piotroski", "minervini"))
