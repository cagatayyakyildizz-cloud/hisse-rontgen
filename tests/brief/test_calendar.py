from datetime import date, datetime, time

from backend.brief.calendar import IST, final_bar_day, news_window, parse_brief_time, skipped_days, target_day

T = time(18, 30)
DAYS = [date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]


def test_after_close_targets_today():
    assert target_day(datetime(2026, 12, 1, 18, 45, tzinfo=IST), DAYS, T) == date(2026, 12, 1)


def test_morning_targets_previous_trading_day():
    assert target_day(datetime(2026, 12, 1, 11, 0, tzinfo=IST), DAYS, T) == date(2026, 11, 30)


def test_weekend_targets_friday():
    assert target_day(datetime(2026, 11, 29, 20, 0, tzinfo=IST), DAYS[:2], T) == date(2026, 11, 27)


def test_naive_now_is_treated_as_istanbul():
    assert target_day(datetime(2026, 12, 1, 18, 45), DAYS, T) == date(2026, 12, 1)


def test_aware_now_in_other_zone_converted_to_istanbul():
    from datetime import timezone
    # 16:00 UTC = 19:00 IST
    assert target_day(datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc), DAYS, T) == date(2026, 12, 1)


def test_no_earlier_day_returns_none():
    assert target_day(datetime(2026, 11, 26, 9, 0, tzinfo=IST), DAYS, T) is None
    assert target_day(datetime(2026, 12, 1, 12, 0, tzinfo=IST), [], T) is None


def test_skipped_days_between_last_brief_and_target():
    assert skipped_days(date(2026, 12, 1), date(2026, 11, 26), DAYS) == [date(2026, 11, 27), date(2026, 11, 30)]


def test_skipped_days_without_last_brief_is_empty():
    assert skipped_days(date(2026, 12, 1), None, DAYS) == []


def test_monday_window_covers_weekend():
    start, end = news_window(date(2026, 11, 30), DAYS, T)
    assert start == datetime(2026, 11, 27, 18, 30, tzinfo=IST) and end == datetime(2026, 11, 30, 18, 30, tzinfo=IST)


def test_window_without_previous_day_uses_three_days_back():
    start, end = news_window(date(2026, 11, 26), DAYS, T)
    assert start == datetime(2026, 11, 23, 18, 30, tzinfo=IST) and end == datetime(2026, 11, 26, 18, 30, tzinfo=IST)


def test_parse_brief_time():
    assert parse_brief_time("18:30") == time(18, 30)
    assert parse_brief_time("9:05") == time(9, 5)
    assert parse_brief_time("saçma") == time(18, 30)
    assert parse_brief_time("25:99") == time(18, 30)
    assert parse_brief_time("") == time(18, 30)


def test_final_bar_day_drops_intraday_non_bist_bar_until_d_plus_1_0100():
    d = date(2026, 12, 1)
    assert final_bar_day(d, datetime(2026, 12, 1, 18, 31, tzinfo=IST), is_bist=False) == date(2026, 11, 30)
    assert final_bar_day(d, datetime(2026, 12, 2, 0, 59, tzinfo=IST), is_bist=False) == date(2026, 11, 30)
    assert final_bar_day(d, datetime(2026, 12, 2, 1, 0, tzinfo=IST), is_bist=False) == d
    assert final_bar_day(d, datetime(2026, 12, 2, 2, 0, tzinfo=IST), is_bist=False) == d
    assert final_bar_day(d, datetime(2026, 12, 1, 18, 31, tzinfo=IST), is_bist=True) == d
    assert final_bar_day(d, datetime(2026, 12, 1, 23, 31), is_bist=False) == date(2026, 11, 30)  # naive = IST
    assert final_bar_day(d, None, is_bist=False) == d
