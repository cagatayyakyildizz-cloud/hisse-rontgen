from backend import storage


def test_save_and_get_brief_roundtrip():
    storage.save_brief("2026-12-01", "ok", "rules", None, "<p>x</p>", {"date": "2026-12-01"}, [])
    b = storage.get_brief("2026-12-01")
    assert b["html"] == "<p>x</p>" and b["facts"]["date"] == "2026-12-01" and b["errors"] == []


def test_list_briefs_desc_without_html():
    for d in ("2026-11-27", "2026-12-01", "2026-11-28"):
        storage.save_brief(d, "ok", "ai", "m", "<p/>", {}, [])
    rows = storage.list_briefs()
    assert [r["date"] for r in rows] == ["2026-12-01", "2026-11-28", "2026-11-27"]
    assert "html" not in rows[0]


def test_latest_brief_before_skips_errors():
    storage.save_brief("2026-11-27", "ok", "ai", "m", "", {"date": "2026-11-27"}, [])
    storage.save_brief("2026-11-28", "error", None, None, "", {}, ["x"])
    assert storage.latest_brief_before("2026-12-01")["date"] == "2026-11-27"


def test_seen_items_only_earlier_days_count():
    storage.mark_seen("kap", ["1", "2"], "2026-11-28")
    storage.mark_seen("kap", ["2", "3"], "2026-12-01")   # 2 ilk görüldüğü günü korur
    assert storage.seen_before("kap", ["1", "2", "3"], "2026-12-01") == {"1", "2"}
