"""Makro veriler: TCMB EVDS son değerleri ve PPK takvimi."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Callable

import requests

# EVDS 3 web servisi. Resmi kullanım kılavuzuna göre anahtar HTTP başlığında ("key") gönderilir.
EVDS_BASE = "https://evds3.tcmb.gov.tr/igmevdsms-dis/"

# (key, ad, evds_kodu). Yalnızca doğrulanabilen kod: USD/TRY döviz alış kuru (TCMB EVDS
# Web Servis Kullanım Kılavuzu örnekleri, TP.DK.USD.*.YTL ailesi). Politika faizi, TÜFE yıllık
# ve brüt rezerv kodları resmi bir sayfadan doğrulanamadığı için bilerek eklenmedi.
EVDS_SERIES: list[tuple[str, str, str]] = [
    ("USDTRY_ALIS", "USD/TRY döviz alış (TCMB)", "TP.DK.USD.A.YTL"),
]

# Kaynak: TCMB takvim sayfası
# https://www.tcmb.gov.tr/wps/wcm/connect/tr/tcmb+tr/main+menu/duyurular/takvim
# (sayfada karar tarihleri özet/rapor tarihleriyle karışık listelenir; karar günleri
# TCMB duyurusuna dayanan haber kaynaklarıyla çapraz kontrol edildi.)
PPK_DATES_2026: list[str] = [
    "2026-01-22", "2026-03-12", "2026-04-22", "2026-06-11",
    "2026-07-23", "2026-09-10", "2026-10-22", "2026-12-10",
]
# 2027: TCMB sayfasında liste tamamlanmamış ve karar günleri ayırt edilemiyor; boş bırakıldı.
PPK_DATES_2027: list[str] = []


def _to_float(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(str(v).replace(",", "."))
    except ValueError:
        return None
    return f if math.isfinite(f) else None


def _parse_tarih(s) -> date | None:
    try:
        return datetime.strptime(str(s), "%d-%m-%Y").date()
    except ValueError:
        return None


def evds_latest(api_key: str | None, d: date, get: Callable = requests.get) -> dict:
    if not api_key:
        return {"items": [], "error": "EVDS anahtarı tanımlı değil"}
    items: list[dict] = []
    errors: list[str] = []
    start = (d - timedelta(days=120)).strftime("%d-%m-%Y")
    end = d.strftime("%d-%m-%Y")
    for key, name, code in EVDS_SERIES:
        try:
            url = f"{EVDS_BASE}series={code}&startDate={start}&endDate={end}&type=json"
            resp = get(url, headers={"key": api_key}, timeout=15)
            resp.raise_for_status()
            rows = resp.json()["items"]
            if not isinstance(rows, list):
                raise ValueError("beklenmeyen EVDS yanıtı")
            col = code.replace(".", "_")
            best: tuple[date, float] | None = None
            for row in rows:
                if not isinstance(row, dict):
                    continue
                day, val = _parse_tarih(row.get("Tarih")), _to_float(row.get(col))
                if day is None or val is None or day > d:
                    continue
                if best is None or day > best[0]:
                    best = (day, val)
            if best is None:
                errors.append(f"{name}: veri yok")
                continue
            items.append({"key": key, "name": name, "value": best[1],
                          "period": best[0].strftime("%d-%m-%Y"), "as_of": best[0].isoformat()})
        except Exception as e:  # ağ, HTTP, JSON, şema: brif durmaz
            errors.append(f"{name}: {type(e).__name__}: {e}")
    error = "; ".join(errors) if errors else None
    if error:
        error = error.replace(api_key, "***")
    return {"items": items, "error": error}


def upcoming_ppk(d: date, days: int = 7) -> list[str]:
    """(d, d+days] aralığındaki PPK karar günleri (ISO)."""
    end = d + timedelta(days=days)
    return sorted(x for x in PPK_DATES_2026 + PPK_DATES_2027 if d < date.fromisoformat(x) <= end)
