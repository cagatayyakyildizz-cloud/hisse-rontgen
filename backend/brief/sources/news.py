"""Haber adaptörü: Google News (şirket başına) + genel ekonomi RSS kaynakları."""
from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import feedparser
import requests

IST = ZoneInfo("Europe/Istanbul")
SUMMARY_MAX = 500
TIMEOUT = 15
HEADERS = {"User-Agent": "hisse-rontgen/1.0"}
GOOGLE = "Google News"
JACCARD_MIN = 0.6

# Geliştirme sırasında tek tek doğrulanmış resmî RSS adresleri (geçerli RSS döndü).
GENERAL_FEEDS: list[tuple[str, str]] = [
    ("AA Ekonomi", "https://www.aa.com.tr/tr/rss/default?cat=ekonomi"),
    ("TRT Haber Ekonomi", "https://www.trthaber.com/ekonomi_articles.rss"),
    ("CNN Türk Ekonomi", "https://www.cnnturk.com/feed/rss/ekonomi/news"),
    ("Bloomberg HT", "https://www.bloomberght.com/rss"),
]

_SUFFIX_RE = re.compile(
    r"\s+(?:A\.?\s?Ş\.?|A\.?\s?S\.?|Anonim\s+Şirketi|Inc\.?|Corp\.?|Corporation|Ltd\.?)\s*$",
    re.IGNORECASE,
)
_TR_MAP = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u"})
_TAG_RE = re.compile(r"<[^>]*>")


def short_name(name: str) -> str:
    out = name.strip()
    while True:
        new = _SUFFIX_RE.sub("", out).strip(" ,")
        if new == out:
            return out
        out = new


def company_query_url(display: str, name: str, is_bist: bool) -> str:
    q = f'"{display}" OR "{short_name(name)}"'
    loc = "hl=tr&gl=TR&ceid=TR:tr" if is_bist else "hl=en-US&gl=US&ceid=US:en"
    return f"https://news.google.com/rss/search?q={quote_plus(q)}&{loc}"


def normalize_url(url: str) -> str:
    if not url:
        return ""
    p = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path, urlencode(query), ""))


def _strip_site_suffix(title: str) -> str:
    head, sep, tail = title.rpartition(" - ")
    return head if sep and head and len(tail) <= 40 else title


def title_key(title: str) -> str:
    t = _strip_site_suffix(title.strip())
    t = t.replace("İ", "i").replace("I", "ı").lower().translate(_TR_MAP)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return t.strip()


def _clean_text(raw: str) -> str:
    """Güvenilmeyen metin: kararlı hale gelene dek unescape + etiket sök, kalan < > at."""
    text = raw or ""
    for _ in range(5):
        new = _TAG_RE.sub(" ", html.unescape(text))
        if new == text:
            break
        text = new
    text = text.replace("<", " ").replace(">", " ")
    return re.sub(r"\s+", " ", text).strip()


def _clean_summary(raw: str) -> str:
    return _clean_text(raw)[:SUMMARY_MAX]


def _published(entry) -> str | None:
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if not st:
        return None
    dt = datetime(*st[:6], tzinfo=timezone.utc)
    return dt.astimezone(IST).isoformat()


class FeedParseError(Exception):
    """200 döndü ama içerik geçerli bir akış değil."""


def parse_feed(xml: bytes | str, source: str, symbols: list[str]) -> list[dict]:
    return _items_from(feedparser.parse(xml), source, symbols)


def _items_from(feed, source: str, symbols: list[str]) -> list[dict]:
    items: list[dict] = []
    for e in feed.entries:
        title = _clean_text(e.get("title") or "")
        if not title:
            continue
        url = e.get("link") or ""
        src = source
        if source == GOOGLE:
            site = (e.get("source") or {}).get("title")
            if not site:
                head, sep, tail = title.rpartition(" - ")
                site = tail if sep and head and len(tail) <= 40 else None
            src = site or GOOGLE
            title = _strip_site_suffix(title)
        key = normalize_url(url) or title_key(title)
        items.append({
            "id": "news:" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10],
            "kind": "news",
            "symbols": list(symbols),
            "title": title,
            "source": src,
            "url": url,
            "published": _published(e),
            "subject": None,
            "summary_untrusted": _clean_summary(e.get("summary") or e.get("description") or ""),
            "related_sources": [],
        })
    return items


def _to_ist(dt: datetime) -> datetime:
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)


def in_window(items: list[dict], start: datetime, end: datetime) -> list[dict]:
    """start < yayın <= end; yayın tarihi olmayanlar atılır."""
    start, end = _to_ist(start), _to_ist(end)
    out = []
    for it in items:
        if not it.get("published"):
            continue
        if start < datetime.fromisoformat(it["published"]) <= end:
            out.append(it)
    return out


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def group_duplicates(items: list[dict]) -> list[dict]:
    far = datetime.max.replace(tzinfo=timezone.utc)
    ordered = sorted(items, key=lambda i: datetime.fromisoformat(i["published"]) if i.get("published") else far)
    groups: list[tuple[set[str], dict]] = []
    for it in ordered:
        toks = set(title_key(it["title"]).split())
        for gtoks, rep in groups:
            if _jaccard(toks, gtoks) >= JACCARD_MIN:
                for s in [it["source"], *it.get("related_sources", [])]:
                    if s != rep["source"] and s not in rep["related_sources"]:
                        rep["related_sources"].append(s)
                for sym in it.get("symbols", []):
                    if sym not in rep["symbols"]:
                        rep["symbols"].append(sym)
                break
        else:
            rep = {**it, "symbols": list(it.get("symbols", [])), "related_sources": list(it.get("related_sources", []))}
            groups.append((toks, rep))
    return [rep for _, rep in groups]


def _fetch(get: Callable, url: str, source: str, symbols: list[str]) -> list[dict]:
    resp = get(url, timeout=TIMEOUT, headers=HEADERS)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    if feed.bozo and not feed.entries:
        raise FeedParseError(source)
    return _items_from(feed, source, symbols)


def fetch_news(
    stocks: list[dict],
    start: datetime,
    end: datetime,
    get: Callable = requests.get,
) -> tuple[dict[str, list[dict]], list[str]]:
    """({"company": [...], "general": [...]}, hatalar). Hiçbir akış hatası fırlatmaz."""
    errors: list[str] = []
    company: list[dict] = []
    general: list[dict] = []
    for s in stocks:
        try:
            url = company_query_url(s["display"], s["name"], s["is_bist"])
            company += _fetch(get, url, GOOGLE, [s["symbol"]])
        except Exception as exc:
            errors.append(f"Haber {s['display']}: {type(exc).__name__}")
    for name, url in GENERAL_FEEDS:
        try:
            general += _fetch(get, url, name, [])
        except Exception as exc:
            errors.append(f"Haber {name}: {type(exc).__name__}")
    # Aynı haber hem şirket hem genel akışta çıkabilir: birlikte gruplanır, sembollü gruplar şirkete gider.
    groups = group_duplicates(in_window(company + general, start, end))
    return (
        {
            "company": [g for g in groups if g["symbols"]],
            "general": [g for g in groups if not g["symbols"]],
        },
        errors,
    )
