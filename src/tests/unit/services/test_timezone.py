import unittest
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from services.contest_session import ContestPhase, ContestSession
from utils.timezone import as_utc, browser_timezone, datetime_input, display_timezone, parse_datetime


class TestTimezone(unittest.TestCase):
    def test_default_and_custom_display_timezone(self):
        system = timezone(timedelta(hours=8))
        self.assertIs(display_timezone("", system), system)
        self.assertEqual(browser_timezone(system), "+08:00")
        self.assertEqual(browser_timezone(UTC), "UTC")
        self.assertEqual(browser_timezone(display_timezone("", ZoneInfo("Asia/Taipei"))), "Asia/Taipei")
        self.assertEqual(browser_timezone(display_timezone("Asia/Kathmandu", system)), "Asia/Kathmandu")

    def test_a_wall_time_uses_the_saved_zone_but_an_explicit_offset_wins(self):
        local = ZoneInfo("Asia/Kathmandu")
        utc = datetime(2026, 12, 25, 6, 15, tzinfo=UTC)
        self.assertEqual(parse_datetime("2026-12-25T12:00", local), utc)
        self.assertEqual(parse_datetime("2026-12-25T01:15-05:00", local), utc)
        self.assertEqual(parse_datetime("2026-12-25T06:15", UTC), utc)
        self.assertEqual(datetime_input(utc, local), "2026-12-25T12:00:00")
        self.assertEqual(as_utc(utc.replace(tzinfo=None)), utc)

    def test_dst_gaps_and_folds_are_not_guessed(self):
        local = ZoneInfo("America/New_York")
        with self.assertRaisesRegex(ValueError, "skipped when clocks move forward.*account time zone to UTC"):
            parse_datetime("2026-03-08T02:30", local)
        with self.assertRaisesRegex(ValueError, "occurs twice.*UTC-04:00 or UTC-05:00.*account time zone to UTC"):
            parse_datetime("2026-11-01T01:30", local)
        for time in ("", "2026-03-08", "not a time"):
            with self.subTest(time=time), self.assertRaisesRegex(ValueError, "Invalid time"):
                parse_datetime(time, local)

    def test_unchanged_fold_keeps_the_original_instant(self):
        local = ZoneInfo("America/New_York")
        previous = datetime(2026, 11, 1, 6, 30, 0, 123456, tzinfo=UTC)
        self.assertEqual(datetime_input(previous, local), "2026-11-01T01:30:00")
        self.assertEqual(parse_datetime(datetime_input(previous, local), local, previous=previous), previous)

    def test_contest_duration_and_boundaries_use_absolute_instants(self):
        local = ZoneInfo("America/New_York")
        start = datetime(2026, 11, 1, 1, 30, tzinfo=local, fold=0)
        end = datetime(2026, 11, 1, 1, 30, tzinfo=local, fold=1)
        session = ContestSession(contest_id=1, acct_id=2, start_time=start, end_time=end)
        self.assertEqual(session.duration, timedelta(hours=1))
        self.assertIs(session.start_time.tzinfo, UTC)
        self.assertIs(session.end_time.tzinfo, UTC)
        self.assertIs(session.phase(start), ContestPhase.RUNNING)
        self.assertIs(session.phase(end), ContestPhase.ENDED)
