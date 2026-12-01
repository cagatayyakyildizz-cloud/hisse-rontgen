"""KAP bildirimleri: izleme listesindeki BIST kodları için kap-client ile çeker."""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

from kap_client import EmptyResponseError, Kap, KapError

IST = ZoneInfo("Europe/Istanbul")
SUMMARY_MAX = 500
PAUSE_SECONDS = 0.5
BLOCKED_MSG = "KAP erişimi engellendi (403/503) — ev ağından çalıştırıldığından emin olun."
# kap-client 1.2 BIST şirketlerinin bulunduğu "IGS" üye türünü taramıyor; listeyi kendimiz çekeriz.
IGS_URL = "https://www.kap.org.tr/tr/api/company/items/IGS/A"
_BLOCKED_RE = re.compile(r"HTTP (403|503)\b")


def _to_ist(dt: datetime) -> datetime:
    # kap-client saat dilimsiz (UTC+3) döndürür.
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)


def _item(ticker: str, d) -> dict:
    published = _to_ist(d.publish_datetime)
    return {
        "id": f"kap:{d.index}",
        "kind": "kap",
        "symbols": [ticker],
        "title": d.subject or d.company_name,
        "source": "KAP",
        "url": d.url,
        "published": published.isoformat(),
        "subject": d.subject or None,
        "summary_untrusted": (d.summary or "")[:SUMMARY_MAX],
        "related_sources": [],
    }


def _error_message(ticker: str, exc: Exception) -> str:
    if isinstance(exc, KapError) and _BLOCKED_RE.search(str(exc)):
        return BLOCKED_MSG
    # Yalnızca kısa mesaj: istek başlıklarını içerebilecek tam repr kullanılmaz.
    return f"KAP {ticker}: {type(exc).__name__}: {str(exc)[:120]}"


def _igs_oids(kap) -> dict[str, str]:
    """{BIST kodu -> mkkMemberOid}. fetch_disclosures 32 haneli OID'yi doğrudan kabul eder."""
    out: dict[str, str] = {}
    for row in kap._http.get(IGS_URL):
        oid = row.get("mkkMemberOid")
        if not oid:
            continue
        for code in str(row.get("stockCode") or "").split(","):
            code = code.strip().upper()
            if code:
                out.setdefault(code, oid)
    return out


def fetch_kap(
    tickers: list[str],
    start: datetime,
    end: datetime,
    client_factory: Callable = Kap,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[list[dict], list[str]]:
    """(öğeler, hata mesajları). Pencere: start < yayın <= end. Şirket başına ayrı hata yönetimi."""
    items: list[dict] = []
    errors: list[str] = []
    start, end = _to_ist(start), _to_ist(end)
    try:
        with client_factory() as kap:
            try:
                oids = _igs_oids(kap)
            except Exception as exc:  # noqa: BLE001 - kod çözümü olmadan ticker ile denenir
                oids = {}
                errors.append(_error_message("IGS listesi", exc))
            for i, ticker in enumerate(tickers):
                if i:
                    sleep(PAUSE_SECONDS)
                try:
                    discs = kap.fetch_disclosures(oids.get(ticker.upper(), ticker), start.date(), end.date())
                except EmptyResponseError:
                    continue
                except Exception as exc:  # noqa: BLE001 - adaptör hatası brifi durdurmaz
                    msg = _error_message(ticker, exc)
                    if msg not in errors:
                        errors.append(msg)
                    continue
                for d in discs:
                    if start < _to_ist(d.publish_datetime) <= end:
                        items.append(_item(ticker, d))
    except Exception as exc:  # noqa: BLE001
        errors.append(_error_message("istemci", exc))
    return items, errors
