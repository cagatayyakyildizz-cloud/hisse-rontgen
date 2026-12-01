from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from kap_client import CompanyNotFoundError, EmptyResponseError, KapError, RateLimitError

from backend.brief.sources.kap import BLOCKED_MSG, fetch_kap

IST = ZoneInfo("Europe/Istanbul")
START = datetime(2026, 11, 28, 18, 30, tzinfo=IST)
END = datetime(2026, 12, 1, 18, 30, tzinfo=IST)


def disc(index=1, at="2026-12-01T10:00:00", subject="Konu", summary="Ozet", company="THY A.O."):
    return SimpleNamespace(
        index=index, publish_datetime=datetime.fromisoformat(at),
        company_name=company, stock_codes="THYAO", subject=subject, summary=summary,
        url=f"https://www.kap.org.tr/tr/Bildirim/{index}",
    )


def fake_kap(discs=(), fail=None, error=None, calls=None, igs=None, igs_error=None):
    """fail: {ticker} -> KapError; error: exception instance to raise for every ticker."""
    fail = fail or set()

    class _Http:
        def get(self, url):
            if igs_error is not None:
                raise igs_error
            return igs or []

    class _Fake:
        _http = _Http()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def fetch_disclosures(self, company, start_date, end_date, **kw):
            if calls is not None:
                calls.append((company, start_date, end_date))
            if error is not None:
                raise error
            if company in fail:
                raise KapError("boom")
            return list(discs)

    return _Fake


def run(tickers, factory):
    return fetch_kap(tickers, START, END, client_factory=factory, sleep=lambda s: None)


def test_kap_filters_window_and_maps_fields():
    items, errs = run(["THYAO"], fake_kap([
        disc(index=1, at="2026-12-01T10:00:00+03:00", subject="Özel Durum Açıklaması"),
        disc(index=2, at="2026-11-20T10:00:00+03:00")]))
    assert [i["id"] for i in items] == ["kap:1"] and items[0]["symbols"] == ["THYAO"] and errs == []
    it = items[0]
    assert it["kind"] == "kap" and it["source"] == "KAP" and it["subject"] == "Özel Durum Açıklaması"
    assert it["url"].endswith("/1") and it["published"] == "2026-12-01T10:00:00+03:00"
    assert it["related_sources"] == []


def test_kap_window_bounds_start_exclusive_end_inclusive():
    items, _ = run(["THYAO"], fake_kap([
        disc(index=1, at="2026-11-28T18:30:00+03:00"),
        disc(index=2, at="2026-12-01T18:30:00+03:00"),
        disc(index=3, at="2026-12-01T18:30:01+03:00")]))
    assert [i["id"] for i in items] == ["kap:2"]


def test_kap_naive_datetime_treated_as_istanbul():
    items, _ = run(["THYAO"], fake_kap([disc(index=5, at="2026-12-01T10:00:00")]))
    assert items[0]["published"] == "2026-12-01T10:00:00+03:00"


def test_kap_passes_date_range_to_client():
    calls = []
    run(["THYAO"], fake_kap([], calls=calls))
    assert calls[0][0] == "THYAO"
    assert str(calls[0][1]) == "2026-11-28" and str(calls[0][2]) == "2026-12-01"


def test_kap_one_company_failure_keeps_others():
    items, errs = run(["THYAO", "BOZUK"], fake_kap([disc(index=1)], fail={"BOZUK"}))
    assert len(items) == 1 and len(errs) == 1 and "BOZUK" in errs[0]


def test_kap_summary_truncated():
    items, _ = run(["THYAO"], fake_kap([disc(index=3, summary="a" * 900)]))
    assert len(items[0]["summary_untrusted"]) == 500


def test_kap_empty_response_is_not_error():
    items, errs = run(["THYAO"], fake_kap(error=EmptyResponseError("no rows")))
    assert items == [] and errs == []


def test_kap_http_403_message():
    items, errs = run(["THYAO"], fake_kap(error=KapError("KAP API returned HTTP 403: forbidden")))
    assert items == [] and errs == [BLOCKED_MSG]
    assert BLOCKED_MSG == "KAP erişimi engellendi (403/503) — ev ağından çalıştırıldığından emin olun."


def test_kap_other_errors_short_message():
    _, errs = run(["XXX"], fake_kap(error=CompanyNotFoundError("XXX")))
    assert "XXX" in errs[0]
    _, errs = run(["THYAO"], fake_kap(error=RateLimitError(3)))
    assert "THYAO" in errs[0]


def test_kap_client_construction_failure_is_error_not_raise():
    def bad():
        raise RuntimeError("no net")
    items, errs = run(["THYAO"], bad)
    assert items == [] and errs


OID = "4028e4a140f2ed720140f376bebb01a7"


def test_kap_resolves_ticker_to_oid_via_igs_and_falls_back():
    calls = []
    igs = [{"stockCode": "AAA, THYAO", "mkkMemberOid": OID}, {"stockCode": "", "mkkMemberOid": "x"}]
    items, errs = run(["THYAO", "YOKLISTE"], fake_kap([disc(index=1)], calls=calls, igs=igs))
    assert [c[0] for c in calls] == [OID, "YOKLISTE"] and errs == []
    assert items[0]["symbols"] == ["THYAO"]


def test_kap_igs_failure_falls_back_to_tickers_and_records_error():
    calls = []
    items, errs = run(["THYAO"], fake_kap([disc(index=1)], calls=calls, igs_error=KapError("down")))
    assert calls[0][0] == "THYAO" and len(items) == 1
    assert len(errs) == 1 and "IGS" in errs[0]


def test_kap_client_pinned_to_minor_version():
    # kap.py ozel kap._http'e dayaniyor: yalnizca 1.2.x ile dogrulandi.
    req = (Path(__file__).resolve().parents[2] / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert [line.strip() for line in req if line.startswith("kap-client")] == ["kap-client==1.2.*"]
