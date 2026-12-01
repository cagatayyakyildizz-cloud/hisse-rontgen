from datetime import date, datetime

import pandas as pd
import pytest
import requests

from backend.brief.calendar import IST
from backend.brief.config import load_settings
from backend.brief.sources.macro import (
    EVDS_SERIES,
    PPK_DATES_2026,
    evds_latest,
    upcoming_ppk,
)
from backend.brief.sources.market import (
    MARKET_SYMBOLS,
    market_quotes,
    quote_from_history,
    trading_days,
)


def hist(closes: dict[str, float]) -> pd.DataFrame:
    idx = pd.to_datetime(list(closes))
    c = list(closes.values())
    return pd.DataFrame(
        {"Open": c, "High": c, "Low": c, "Close": c, "Volume": [1000.0] * len(c)}, index=idx
    )


def test_quote_cut_at_d():
    df = hist({"2026-11-28": 100, "2026-12-01": 102, "2026-12-02": 110})
    q = quote_from_history("XU100", "BIST 100", "XU100.IS", "bist", df, date(2026, 12, 1))
    assert q["close"] == 102 and q["change_pct"] == pytest.approx(2.0) and q["as_of"] == "2026-12-01"
    assert q["missing"] is False and q["volume"] == 1000.0


def test_quote_global_bar_before_d():
    df = hist({"2026-11-26": 100, "2026-11-27": 101})
    q = quote_from_history("SPX", "S&P 500", "^GSPC", "global", df, date(2026, 12, 1))
    assert q["as_of"] == "2026-11-27" and q["close"] == 101


def test_quote_single_bar_and_empty():
    q = quote_from_history("X", "x", "X", "global", hist({"2026-12-01": 5}), date(2026, 12, 1))
    assert q["close"] == 5 and q["change_pct"] is None and q["missing"] is False
    q = quote_from_history("X", "x", "X", "global", pd.DataFrame(), date(2026, 12, 1))
    assert q["missing"] is True and q["close"] is None and q["as_of"] is None
    q = quote_from_history("X", "x", "X", "global", hist({"2026-12-05": 5}), date(2026, 12, 1))
    assert q["missing"] is True


def test_failing_symbol_marked_missing():
    def fetch(sym):
        if sym == "XBANK.IS":
            raise RuntimeError("yok")
        return hist({"2026-11-28": 1, "2026-12-01": 1})

    qs = {q["key"]: q for q in market_quotes(date(2026, 12, 1), fetch=fetch)}
    assert qs["XBANK"]["missing"] is True and qs["XU100"]["missing"] is False
    assert len(qs) == len(MARKET_SYMBOLS)


def test_global_intraday_d_bar_dropped_until_d_plus_1_0100():
    d = date(2026, 12, 1)
    fetch = lambda sym: hist({"2026-11-27": 100, "2026-11-30": 101, "2026-12-01": 105})
    early = {q["key"]: q for q in market_quotes(d, fetch=fetch, now=datetime(2026, 12, 1, 18, 31, tzinfo=IST))}
    assert early["SPX"]["as_of"] == "2026-11-30" and early["SPX"]["close"] == 101
    assert early["SPX"]["change_pct"] == pytest.approx(1.0)
    assert early["XU100"]["as_of"] == "2026-12-01" and early["XBANK"]["as_of"] == "2026-12-01"  # BIST degismez
    late = {q["key"]: q for q in market_quotes(d, fetch=fetch, now=datetime(2026, 12, 2, 2, 0, tzinfo=IST))}
    assert late["SPX"]["as_of"] == "2026-12-01" and late["SPX"]["close"] == 105


def test_trading_days():
    df = hist({"2026-11-30": 1, "2026-11-28": 1, "2026-12-01": 1})
    assert trading_days(df) == [date(2026, 11, 28), date(2026, 11, 30), date(2026, 12, 1)]


def test_evds_without_key():
    assert evds_latest(None, date(2026, 12, 1))["error"] == "EVDS anahtarı tanımlı değil"


def test_evds_http_error_does_not_raise():
    def bad_get(*a, **k):
        raise requests.ConnectionError("x")

    assert evds_latest("k", date(2026, 12, 1), get=bad_get)["error"]


class _Resp:
    def __init__(self, payload, status=200):
        self._p, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._p


def test_evds_parses_latest_value_not_after_d_and_sends_key_header():
    key, name, code = EVDS_SERIES[0]
    col = code.replace(".", "_")
    seen = {}

    def get(url, headers=None, timeout=None, **k):
        seen["url"], seen["headers"] = url, headers
        return _Resp({"items": [
            {"Tarih": "28-11-2026", col: "40,5"},
            {"Tarih": "01-12-2026", col: "41.25"},
            {"Tarih": "02-12-2026", col: "99"},
            {"Tarih": "30-11-2026", col: None},
        ]})

    r = evds_latest("KEY", date(2026, 12, 1), get=get)
    assert r["error"] is None and seen["headers"]["key"] == "KEY" and code in seen["url"]
    it = r["items"][0]
    assert it["key"] == key and it["value"] == 41.25 and it["as_of"] == "2026-12-01"


def test_evds_bad_payload_gives_error():
    r = evds_latest("k", date(2026, 12, 1), get=lambda *a, **k: _Resp(["x"]))
    assert r["items"] == [] and r["error"]
    r = evds_latest("k", date(2026, 12, 1), get=lambda *a, **k: _Resp({}, status=403))
    assert r["error"]


def test_evds_error_redacts_api_key():
    def get(*a, **k):
        raise RuntimeError("bad SECRETKEY123")

    r = evds_latest("SECRETKEY123", date(2026, 12, 1), get=get)
    assert r["error"] and "SECRETKEY123" not in r["error"] and "***" in r["error"]


def test_evds_skips_bad_rows_and_nonfinite_values():
    key, name, code = EVDS_SERIES[0]
    col = code.replace(".", "_")
    rows = ["x", None, 5, {"Tarih": "28-11-2026", col: "40,5"},
            {"Tarih": "30-11-2026", col: "nan"}, {"Tarih": "01-12-2026", col: "inf"}]
    r = evds_latest("k", date(2026, 12, 1), get=lambda *a, **k: _Resp({"items": rows}))
    assert r["items"][0]["value"] == 40.5 and r["items"][0]["as_of"] == "2026-11-28"
    r = evds_latest("k", date(2026, 12, 1), get=lambda *a, **k: _Resp({"items": "yok"}))
    assert r["items"] == [] and r["error"]


def test_upcoming_ppk_window():
    assert "2026-12-10" in PPK_DATES_2026
    assert upcoming_ppk(date(2026, 12, 3)) == ["2026-12-10"]
    assert upcoming_ppk(date(2026, 12, 10)) == []  # d hariç
    assert upcoming_ppk(date(2026, 12, 9)) == ["2026-12-10"]
    assert upcoming_ppk(date(2026, 12, 2)) == []  # d+7 = 12-09


def test_settings_env_overrides_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("BRIEF_TIME=19:00\nGEMINI_MODEL=a\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_MODEL", "b")
    s = load_settings(root=tmp_path)
    assert s["BRIEF_TIME"] == "19:00" and s["GEMINI_MODEL"] == "b"


def test_settings_defaults_quotes_comments(tmp_path, monkeypatch):
    for k in ("GEMINI_API_KEY", "GEMINI_MODEL", "EVDS_API_KEY", "BRIEF_TIME"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings(root=tmp_path)
    assert s == {"GEMINI_API_KEY": None, "GEMINI_MODEL": "gemini-flash-latest",
                 "EVDS_API_KEY": None, "BRIEF_TIME": "18:30"}
    (tmp_path / ".env").write_text('# yorum\n\nEVDS_API_KEY="abc"\nGEMINI_API_KEY = \'z\'\n', encoding="utf-8")
    s = load_settings(root=tmp_path)
    assert s["EVDS_API_KEY"] == "abc" and s["GEMINI_API_KEY"] == "z"
