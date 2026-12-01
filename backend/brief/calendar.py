"""Brif takvimi: hedef gün (D), atlanan günler ve haber penceresi."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Europe/Istanbul")
DEFAULT_BRIEF_TIME = time(18, 30)
# BIST dışı seriler (ABD/Avrupa endeksleri, emtia, döviz, faiz) D günü 18:30'da hâlâ işlem görür;
# D çubuğu ancak D+1 01:00 (İstanbul) sonrasında kesin kapanış sayılır.
NON_BIST_FINAL_AT = time(1, 0)


def final_bar_day(d: date, now: datetime | None, is_bist: bool) -> date:
    """Kesin kapanışı alınabilecek son gün: BIST için D; BIST dışı için D+1 01:00'dan önce D-1.

    `now` None ise (geriye dönük/test) kesme yapılmaz. `now` naive ise İstanbul saati sayılır.
    """
    if is_bist or now is None:
        return d
    now = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    if now >= datetime.combine(d + timedelta(days=1), NON_BIST_FINAL_AT, tzinfo=IST):
        return d
    return d - timedelta(days=1)


def parse_brief_time(s: str) -> time:
    """"18:30" -> time(18, 30); hatalıysa 18:30."""
    try:
        hh, mm = str(s).strip().split(":")
        return time(int(hh), int(mm))
    except (ValueError, TypeError, AttributeError):
        return DEFAULT_BRIEF_TIME


def target_day(now: datetime, trading_days: list[date], brief_time: time) -> date | None:
    """Brifin ele aldığı işlem günü. `now` naive ise İstanbul saati sayılır."""
    now = now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)
    today = now.date()
    if today in trading_days and now.time() >= brief_time:
        return today
    earlier = [d for d in trading_days if d < today]
    return max(earlier) if earlier else None


def skipped_days(target: date, last_brief: date | None, trading_days: list[date]) -> list[date]:
    """last_brief < d < target olan işlem günleri."""
    if last_brief is None:
        return []
    return [d for d in trading_days if last_brief < d < target]


def news_window(target: date, trading_days: list[date], brief_time: time) -> tuple[datetime, datetime]:
    """(önceki işlem günü brif saati, hedef gün brif saati], İstanbul saatiyle."""
    earlier = [d for d in trading_days if d < target]
    start_day = max(earlier) if earlier else target - timedelta(days=3)
    return (
        datetime.combine(start_day, brief_time, tzinfo=IST),
        datetime.combine(target, brief_time, tzinfo=IST),
    )
