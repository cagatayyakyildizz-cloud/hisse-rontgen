"""Brif API uc noktalari ve zamanlayici telafisi (ag yok)."""
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import scheduler, storage


@pytest.fixture
def client():
    app_module._brief_state.update(running=False, last_result=None, started_at=None)
    return TestClient(app_module.app)


class SyncThread:
    """threading.Thread yerine: start() hedefi hemen ayni parcacikta calistirir."""
    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


def test_list_and_get_brief(client):
    storage.save_brief("2026-12-01", "ok", "rules", None, "<p>x</p>", {"big": 1}, [])
    assert client.get("/api/briefs").json()["items"][0]["date"] == "2026-12-01"
    body = client.get("/api/briefs/2026-12-01").json()
    assert body["html"] == "<p>x</p>" and "facts" not in body
    missing = client.get("/api/briefs/2026-12-02")
    assert missing.status_code == 404 and missing.json()["detail"] == "Bu tarih için brif yok."
    assert client.get("/api/briefs/../../etc").status_code in (404, 422)
    assert client.get("/api/briefs/abc").status_code == 422


def test_run_endpoint_starts_background(client, monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "run_brief", lambda **k: calls.append(k) or {"status": "ok", "date": "2026-12-01"})
    monkeypatch.setattr(app_module, "threading", SimpleNamespace(Thread=SyncThread, Lock=threading.Lock))
    assert client.post("/api/briefs/run?force=true").json()["started"] is True
    assert calls == [{"force": True}]
    st = client.get("/api/briefs/status").json()
    assert st["running"] is False and st["last_result"]["status"] == "ok"


def test_run_endpoint_busy(client):
    app_module._brief_state["running"] = True
    assert client.post("/api/briefs/run").json() == {"started": False, "reason": "busy"}
    assert client.get("/api/briefs/status").json()["running"] is True


def test_worker_resets_running_on_exception(monkeypatch):
    def boom(**k):
        raise RuntimeError("x")
    monkeypatch.setattr(app_module, "run_brief", boom)
    app_module._brief_state["running"] = True
    app_module._brief_worker(False)
    assert app_module._brief_state["running"] is False
    assert app_module._brief_state["last_result"]["status"] == "error"


def test_maybe_run_brief_throttles(monkeypatch):
    monkeypatch.setitem(scheduler._state, "last_brief_attempt", None)
    monkeypatch.setitem(scheduler._state, "brief_fails", 0)
    calls = []
    runner = lambda: calls.append(1) or {"status": "ok"}
    assert scheduler.maybe_run_brief(runner, now=1000.0) is True
    assert scheduler.maybe_run_brief(runner, now=1000.0 + scheduler.BRIEF_RETRY_SEC - 1) is False
    assert scheduler.maybe_run_brief(runner, now=1000.0 + scheduler.BRIEF_RETRY_SEC) is True
    assert len(calls) == 2 and scheduler._state["last_brief_result"] == {"status": "ok"}


def test_maybe_run_brief_backs_off_after_errors(monkeypatch):
    monkeypatch.setitem(scheduler._state, "last_brief_attempt", None)
    monkeypatch.setitem(scheduler._state, "brief_fails", 0)
    results = iter([{"status": "error"}, {"status": "error"}, {"status": "error"}, {"status": "error"},
                    {"status": "error"}, {"status": "busy"}, {"status": "ok"}])
    calls = []
    runner = lambda: calls.append(1) or next(results)
    retry, cap = scheduler.BRIEF_RETRY_SEC, scheduler.BRIEF_BACKOFF_MAX_SEC
    assert cap == 6 * 60 * 60
    t = 0.0
    assert scheduler.maybe_run_brief(runner, now=t) is True          # 1. hata -> 2x bekle
    for wait in (retry * 2, retry * 4, retry * 8, cap):               # 2.-5. hata: 2**n, 6 saatle sinirli
        assert scheduler.maybe_run_brief(runner, now=t + wait - 1) is False
        t += wait
        assert scheduler.maybe_run_brief(runner, now=t) is True
    assert scheduler._state["brief_fails"] == 5
    assert scheduler.maybe_run_brief(runner, now=t + cap - 1) is False
    t += cap
    assert scheduler.maybe_run_brief(runner, now=t) is True          # busy -> sayac sifirlanir
    assert scheduler._state["brief_fails"] == 0
    assert scheduler.maybe_run_brief(runner, now=t + retry) is True  # normal aralik geri geldi
    assert len(calls) == 7 and scheduler._state["brief_fails"] == 0


def test_maybe_run_brief_never_raises(monkeypatch):
    monkeypatch.setitem(scheduler._state, "last_brief_attempt", None)
    monkeypatch.setitem(scheduler._state, "brief_fails", 0)
    def boom():
        raise RuntimeError("patladi")
    assert scheduler.maybe_run_brief(boom, now=5.0) is True
    assert any("patladi" in e for e in scheduler._state["errors"])
