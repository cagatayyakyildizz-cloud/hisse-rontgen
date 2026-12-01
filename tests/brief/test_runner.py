import json
import os
import time
from datetime import date, datetime

import pytest

from backend import storage
from backend.brief import runner
from backend.brief.calendar import IST
from backend.brief.runner import run_brief
from backend.brief.writer_rules import write_rules

EVENING = datetime(2026, 12, 1, 19, 0, tzinfo=IST)
WL = [{"symbol": "THYAO.IS", "market": "bist"}]


def write_rules_adapter(facts, settings):
    return write_rules(facts)


def _run(fake_deps, **kw):
    kw.setdefault("writer", write_rules_adapter)
    return run_brief(now=EVENING, deps=fake_deps, watchlist_loader=lambda: WL, **kw)


def test_runner_saves_ok_brief(fake_deps):
    r = _run(fake_deps)
    assert r["status"] == "ok" and storage.get_brief("2026-12-01")["status"] == "ok"
    assert not runner.lock_path().exists()


def test_runner_passes_generation_time_to_facts(fake_deps):
    _run(fake_deps)
    facts = storage.get_brief("2026-12-01")["facts"]
    q = {x["key"]: x for x in facts["market"]}
    assert q["SPX"]["as_of"] == "2026-11-30" and q["XU100"]["as_of"] == "2026-12-01"
    assert facts["generated_at"] == EVENING.isoformat(timespec="seconds")


def test_runner_skips_existing_unless_forced(fake_deps):
    _run(fake_deps)
    assert _run(fake_deps)["status"] == "exists"
    assert _run(fake_deps, force=True)["status"] == "ok"


def test_runner_lock_prevents_parallel_run(fake_deps):
    runner.lock_path().parent.mkdir(parents=True, exist_ok=True)
    runner.lock_path().write_text("x")
    assert _run(fake_deps)["status"] == "busy"
    assert storage.get_brief("2026-12-01") is None
    assert runner.lock_path().exists()  # baskasinin kilidine dokunulmaz


def test_runner_stale_lock_is_replaced(fake_deps):
    p = runner.lock_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")
    old = time.time() - 3 * 3600
    os.utime(p, (old, old))
    assert _run(fake_deps)["status"] == "ok"
    assert not p.exists()


def test_runner_error_is_saved(fake_deps):
    def boom(facts, settings):
        raise RuntimeError("patladi")
    r = _run(fake_deps, writer=boom)
    assert r["status"] == "error" and storage.get_brief("2026-12-01")["status"] == "error"
    assert not runner.lock_path().exists()


def test_runner_marks_items_seen(fake_deps):
    _run(fake_deps)
    assert storage.seen_before("kap", ["kap:2"], "2026-12-02") == {"kap:2"}


def test_runner_error_reason_scrubs_settings_secrets(fake_deps, monkeypatch):
    secret = "AIzaSECRETKEY123456"
    monkeypatch.setattr(runner, "load_settings",
                        lambda: {"GEMINI_API_KEY": secret, "BRIEF_TIME": "18:30", "EVDS_API_KEY": None})

    def boom(facts, settings):
        raise RuntimeError(f"401 key={secret}")
    r = _run(fake_deps, writer=boom)
    saved = storage.get_brief("2026-12-01")
    assert r["status"] == "error"
    assert secret not in json.dumps(r) and secret not in saved["html"] and secret not in json.dumps(saved["errors"])


def test_runner_no_target_when_market_fetch_fails(fake_deps):
    def bad(symbol):
        raise RuntimeError("ag yok")
    fake_deps.market_fetch = bad
    assert _run(fake_deps)["status"] == "no_target"


def test_cli_exit_codes_and_json(monkeypatch, capsys):
    seen = {}

    def fake_run(**kw):
        seen.update(kw)
        return {"status": "error", "date": "2026-12-01", "writer": None, "errors": ["c"]}
    monkeypatch.setattr(runner, "run_brief", fake_run)
    assert runner.main(["--date", "2026-12-01", "--force"]) == 1
    assert seen == {"day": date(2026, 12, 1), "force": True}
    assert json.loads(capsys.readouterr().out)["status"] == "error"
    monkeypatch.setattr(runner, "run_brief",
                        lambda **kw: {"status": "exists", "date": None, "writer": None, "errors": []})
    assert runner.main([]) == 0
    with pytest.raises(SystemExit) as e:
        runner.main(["--date", "bozuk"])
    assert e.value.code == 2


def test_cli_non_ascii_result_survives_narrow_stdout(monkeypatch):
    import io
    import sys
    monkeypatch.setattr(runner, "run_brief",
                        lambda **kw: {"status": "ok", "date": None, "writer": None, "errors": ["312 \u20ba \u2192"]})
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buf, encoding="cp1254"))
    assert runner.main([]) == 0
    sys.stdout.flush()
    assert json.loads(buf.getvalue().decode("ascii"))["errors"] == ["312 \u20ba \u2192"]


def test_runner_mark_seen_failure_keeps_ok(fake_deps, monkeypatch):
    def bad(*a, **k):
        raise RuntimeError("db kilitli")
    monkeypatch.setattr(storage, "mark_seen", bad)
    r = _run(fake_deps)
    assert r["status"] == "ok" and any("işaretlenemedi" in e for e in r["errors"])
    assert storage.get_brief("2026-12-01")["status"] == "ok"


def test_runner_never_raises_on_settings_or_save_failure(fake_deps, monkeypatch):
    def bad_settings():
        raise RuntimeError("env bozuk")
    real = runner.load_settings
    monkeypatch.setattr(runner, "load_settings", bad_settings)
    assert _run(fake_deps)["status"] == "error"
    assert not runner.lock_path().exists()
    monkeypatch.setattr(runner, "load_settings", real)

    def bad_save(*a, **k):
        raise RuntimeError("disk dolu")
    monkeypatch.setattr(storage, "save_brief", bad_save)
    assert _run(fake_deps)["status"] == "error"


def test_runner_failed_force_keeps_existing_ok_brief(fake_deps):
    _run(fake_deps)
    before = storage.get_brief("2026-12-01")

    def boom(facts, settings):
        raise RuntimeError("patladi")
    r = _run(fake_deps, writer=boom, force=True)
    after = storage.get_brief("2026-12-01")
    assert r["status"] == "error" and after["status"] == "ok" and after["html"] == before["html"]
