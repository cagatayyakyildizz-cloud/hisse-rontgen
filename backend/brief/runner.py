"""Brif çalıştırıcısı: kilit, olgu -> yazar -> HTML -> kayıt, ve CLI."""
from __future__ import annotations

import argparse
import html as html_lib
import json
import logging
import os
import sys
import time as time_mod
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from backend import storage
from backend.brief import facts as facts_mod
from backend.brief.calendar import IST, parse_brief_time, target_day
from backend.brief.config import load_settings
from backend.brief.facts import Deps
from backend.brief.render import render_html
from backend.brief.sources.market import trading_days as xu_trading_days
from backend.brief.writer_ai import write_ai

log = logging.getLogger(__name__)

LOCK_STALE_SECONDS = 2 * 60 * 60
REASON_LIMIT = 200


def lock_path() -> Path:
    return storage.db_path().parent / "brief.lock"


def _acquire_lock() -> bool:
    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                stale = time_mod.time() - path.stat().st_mtime > LOCK_STALE_SECONDS
            except OSError:
                stale = False
            if attempt == 0 and stale:
                try:
                    path.unlink()
                except OSError:
                    return False
                continue
            return False
        with os.fdopen(fd, "w") as f:
            f.write(f"{os.getpid()} {datetime.now(IST).isoformat(timespec='seconds')}")
        return True
    return False


def _release_lock() -> None:
    try:
        lock_path().unlink()
    except OSError:
        pass


def _short_reason(exc: BaseException, settings: dict) -> str:
    reason = f"{type(exc).__name__}: {exc}"
    for v in settings.values():
        if isinstance(v, str) and len(v) >= 8:
            reason = reason.replace(v, "***")
    return reason[:REASON_LIMIT]


def _error_html(d: date, reason: str) -> str:
    return ('<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>Günlük Brif</title></head><body>'
            f"<h1>Günlük Brif {html_lib.escape(d.isoformat())}</h1>"
            "<p>Bu brif üretilemedi.</p>"
            f"<p>Neden: {html_lib.escape(reason)}</p></body></html>")


def _result(status: str, d: date | None = None, writer: str | None = None, errors: list[str] | None = None) -> dict:
    return {"status": status, "date": d.isoformat() if d else None, "writer": writer, "errors": errors or []}


def _default_watchlist() -> list[dict]:
    from backend.app import _load_watchlist  # geç içe aktarma: döngüyü önler
    return _load_watchlist()


def run_brief(*, day: date | None = None, force: bool = False, now: datetime | None = None,
              deps: Deps | None = None, watchlist_loader: Callable[[], list[dict]] | None = None,
              writer: Callable[[dict, dict], dict] | None = None) -> dict:
    if not _acquire_lock():
        return _result("busy", errors=["başka bir brif çalışıyor"])
    try:
        return _run_locked(day, force, now, deps, watchlist_loader, writer)
    finally:
        _release_lock()


def _run_locked(day, force, now, deps, watchlist_loader, writer) -> dict:
    settings = load_settings()
    now = now or datetime.now(IST)
    writer = writer or write_ai
    watchlist_loader = watchlist_loader or _default_watchlist
    deps = deps or Deps.live(settings)

    try:
        days = xu_trading_days(deps.market_fetch("XU100.IS"))
    except Exception as exc:
        return _result("no_target", errors=[_short_reason(exc, settings)])
    d = day or target_day(now, days, parse_brief_time(settings.get("BRIEF_TIME")))
    if d is None:
        return _result("no_target", errors=["hedef işlem günü bulunamadı"])

    if not force:
        existing = storage.get_brief(d.isoformat())
        if existing and existing["status"] == "ok":
            return _result("exists", d, existing.get("writer"))

    facts: dict = {}
    try:
        facts = facts_mod.build_facts(d, watchlist_loader(), settings, deps, days)
        text = writer(facts, settings)
        html = render_html(facts, text)
    except Exception as exc:
        log.exception("brif uretilemedi")
        reason = _short_reason(exc, settings)
        try:
            storage.save_brief(d.isoformat(), "error", None, None, _error_html(d, reason), facts or {}, [reason])
        except Exception:
            log.exception("hata brifi kaydedilemedi")
        return _result("error", d, errors=[reason])

    errors = list(facts.get("errors", []))
    storage.save_brief(d.isoformat(), "ok", text["writer"], text.get("model"), html, facts, errors)
    storage.mark_seen("kap", [i["id"] for i in facts.get("kap", [])], d.isoformat())
    news = facts.get("news") or {}
    storage.mark_seen("news", [i["id"] for k in ("company", "general") for i in news.get(k, [])], d.isoformat())
    return _result("ok", d, text["writer"], errors)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m backend.brief.runner")
    p.add_argument("--date", help="YYYY-MM-DD")
    p.add_argument("--force", action="store_true")
    args = p.parse_args(argv)
    day = None
    if args.date:
        try:
            day = date.fromisoformat(args.date)
        except ValueError:
            p.error(f"geçersiz tarih: {args.date} (YYYY-MM-DD bekleniyor)")
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    result = run_brief(day=day, force=args.force)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] in ("ok", "exists", "no_target") else 1


if __name__ == "__main__":
    sys.exit(main())
