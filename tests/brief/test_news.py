from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from backend.brief.sources.news import (
    GENERAL_FEEDS,
    company_query_url,
    fetch_news,
    group_duplicates,
    in_window,
    normalize_url,
    parse_feed,
    title_key,
)

IST = ZoneInfo("Europe/Istanbul")
FIXTURE = Path(__file__).parent / "fixtures" / "google_news_thyao.xml"
START = datetime(2026, 11, 30, 18, 30, tzinfo=IST)
END = datetime(2026, 12, 1, 18, 30, tzinfo=IST)
STOCK = {"symbol": "THYAO.IS", "display": "THYAO", "name": "Türk Hava Yolları A.Ş.", "is_bist": True}


def _items():
    return parse_feed(FIXTURE.read_bytes(), "Google News", ["THYAO.IS"])


def test_parse_and_window_fixture():
    items = _items()
    kept = in_window(items, START, END)
    assert len(items) == 3 and len(kept) == 2


def test_parse_fields():
    first = _items()[0]
    assert first["kind"] == "news" and first["id"].startswith("news:") and len(first["id"]) == 15
    assert first["source"] == "Bloomberg HT"
    assert first["published"] == "2026-12-01T09:00:00+03:00"
    assert "<" not in first["summary_untrusted"] and len(first["summary_untrusted"]) <= 500
    assert first["symbols"] == ["THYAO.IS"] and first["related_sources"] == []


def test_duplicates_grouped_keep_earliest():
    g = group_duplicates(in_window(_items(), START, END))
    assert len(g) == 1 and g[0]["related_sources"] == ["Ekonomim"]
    assert g[0]["source"] == "Bloomberg HT"


def test_group_merges_symbols():
    a = {"title": "Aselsan sözleşme imzaladı", "source": "A", "published": "2026-12-01T09:00:00+03:00", "symbols": ["ASELS.IS"], "related_sources": []}
    b = {"title": "Aselsan sözleşme imzaladı - B", "source": "B", "published": "2026-12-01T10:00:00+03:00", "symbols": ["THYAO.IS"], "related_sources": []}
    g = group_duplicates([b, a])
    assert len(g) == 1 and g[0]["source"] == "A" and sorted(g[0]["symbols"]) == ["ASELS.IS", "THYAO.IS"]


def test_title_key_normalizes_turkish_and_site_suffix():
    assert title_key("THY'den Yeni Uçak Siparişi - Bloomberg HT") == title_key("thy den yeni ucak siparisi")
    assert title_key("İĞNE Çöp Şu Ünlü Ö ı") == "igne cop su unlu o i"


def test_normalize_url():
    assert normalize_url("HTTPS://Example.COM/a?utm_source=x&id=2#frag") == "https://example.com/a?id=2"


def test_company_query_url():
    u = company_query_url("THYAO", "Türk Hava Yolları A.Ş.", True)
    assert u.startswith("https://news.google.com/rss/search?q=")
    assert "hl=tr&gl=TR&ceid=TR:tr" in u
    assert "%22THYAO%22+OR+%22T%C3%BCrk+Hava+Yollar%C4%B1%22" in u
    us = company_query_url("AAPL", "Apple Inc.", False)
    assert "hl=en-US&gl=US&ceid=US:en" in us and "%22Apple%22" in us and "Inc" not in us


def test_general_feeds_declared():
    assert 3 <= len(GENERAL_FEEDS) <= 5 and all(u.startswith("https://") for _, u in GENERAL_FEEDS)


def test_feed_error_reported_not_raised():
    def bad_get(*a, **k):
        raise requests.Timeout("t")
    out, errs = fetch_news([STOCK], START, END, get=bad_get)
    assert out == {"company": [], "general": []} and errs
    assert all(len(e) < 80 and "Timeout" in e for e in errs)


def test_fetch_news_with_fake_get():
    class Resp:
        status_code = 200
        content = FIXTURE.read_bytes()
        def raise_for_status(self):
            pass
    calls = []
    def fake_get(url, timeout=None, headers=None):
        calls.append(url)
        return Resp()
    out, errs = fetch_news([STOCK], START, END, get=fake_get)
    assert errs == [] and len(out["company"]) == 1
    assert out["company"][0]["symbols"] == ["THYAO.IS"]
    assert len(calls) == 1 + len(GENERAL_FEEDS)


def _rss(*items: tuple[str, str, str]) -> bytes:
    body = "".join(f"<item><title>{t}</title><link>{link}</link><pubDate>{pub}</pubDate></item>"
                   for t, link, pub in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


def test_same_story_in_company_and_general_feeds_listed_once():
    story = "THY yeni uçak siparişini açıkladı"
    feeds = {
        "news.google.com": _rss((f"{story} - Bloomberg HT", "https://bloomberght.com/1", "Tue, 01 Dec 2026 07:00:00 GMT")),
        GENERAL_FEEDS[0][1]: _rss((story, "https://aa.com.tr/1", "Tue, 01 Dec 2026 06:00:00 GMT"),
                                  ("Merkez Bankası rezervleri arttı", "https://aa.com.tr/2", "Tue, 01 Dec 2026 08:00:00 GMT")),
    }

    class Resp:
        status_code = 200
        def __init__(self, content):
            self.content = content
        def raise_for_status(self):
            pass

    def fake_get(url, timeout=None, headers=None):
        return Resp(next((c for k, c in feeds.items() if k in url), _rss()))

    out, errs = fetch_news([STOCK], START, END, get=fake_get)
    assert errs == []
    assert [i["title"] for i in out["company"]] == [story]
    assert out["company"][0]["symbols"] == ["THYAO.IS"] and out["company"][0]["related_sources"] == ["Bloomberg HT"]
    assert out["company"][0]["source"] == GENERAL_FEEDS[0][0]  # en erken yayın temsilci
    assert [i["title"] for i in out["general"]] == ["Merkez Bankası rezervleri arttı"]


def _hostile_xml():
    return b"""<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>
<item><title>A &amp;lt;b&amp;gt;x&amp;lt;/b&amp;gt; &lt;img src=x onerror=alert(1)&gt; hi</title>
<link>https://e.com/1</link><pubDate>Tue, 01 Dec 2026 06:00:00 GMT</pubDate>
<description>&amp;lt;script&amp;gt;alert(1)&amp;lt;/script&amp;gt; Okunur metin</description></item>
</channel></rss>"""


def test_hostile_title_and_summary_neutralised():
    it = parse_feed(_hostile_xml(), "X", [])[0]
    for field in ("title", "summary_untrusted"):
        assert "<" not in it[field] and ">" not in it[field]
    assert "hi" in it["title"] and it["title"].startswith("A x")
    assert "Okunur metin" in it["summary_untrusted"]


def test_invalid_feed_reports_error():
    class Resp:
        status_code = 200
        content = b"<html><body>not a feed"
        def raise_for_status(self):
            pass
    out, errs = fetch_news([], START, END, get=lambda *a, **k: Resp())
    assert out == {"company": [], "general": []}
    assert len(errs) == len(GENERAL_FEEDS) and all("FeedParseError" in e for e in errs)
