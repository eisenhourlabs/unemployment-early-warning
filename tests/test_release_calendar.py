"""
The "Next releases" table: a release that is already out is not shown as the next one, and a missing date says why.
Run:  .venv/bin/python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "site"))
import build_site  # noqa: E402

HEADER = "release,next_date,following_date,detail,time_et,schedule_source,source_url\n"


def utc(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def table(rows: str, built: datetime, bls=()) -> list[dict]:
    """bls: the dates in config/bls_release_dates.csv (none unless given)."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "release_calendar.csv"
        path.write_text(HEADER + rows, encoding="utf-8")
        with mock.patch.object(build_site, "bls_dates", lambda release: list(bls)):
            return build_site.release_calendar(built, path)


class UpcomingRelease(unittest.TestCase):
    # 8:30 am Eastern on 10 December 2026 is 13:30 UTC (winter time).
    def test_release_day_before_the_release(self):
        self.assertEqual(build_site.upcoming_release("2026-12-10", "2026-12-17", "8:30 am", utc(10, 13, 29)),
                         "2026-12-10")

    def test_release_day_after_the_release(self):
        self.assertEqual(build_site.upcoming_release("2026-12-10", "2026-12-17", "8:30 am", utc(10, 13, 30)),
                         "2026-12-17")

    def test_daylight_time(self):
        before = datetime(2026, 7, 2, 12, 29, tzinfo=timezone.utc)    # 8:30 am Eastern is 12:30 UTC in summer
        after = datetime(2026, 7, 2, 12, 31, tzinfo=timezone.utc)
        self.assertEqual(build_site.upcoming_release("2026-07-02", "", "8:30 am", before), "2026-07-02")
        self.assertEqual(build_site.upcoming_release("2026-07-02", "", "8:30 am", after), "")


class CalendarTable(unittest.TestCase):
    def test_passed_release_with_nothing_later(self):
        row = table("Jobs report,2026-12-04,,Employment Situation,8:30 am,FRED,\n", utc(4, 23))[0]
        self.assertEqual((row["next"], row["time"]), ("next date not yet posted", ""))

    def test_schedule_read_but_empty(self):
        row = table("JOLTS,,,Job Openings,10:00 am,FRED,\n", utc(4, 23))[0]
        self.assertEqual(row["next"], "next date not yet posted")

    def test_schedule_not_read(self):
        row = table("JOLTS,,,,10:00 am,FRED,\n", utc(4, 23))[0]
        self.assertEqual(row["next"], "date not available")

    def test_bls_date_used_when_fred_lists_none(self):
        row = table("Jobs report,2026-12-04,,Employment Situation,8:30 am,FRED,\n", utc(4, 23), ["2026-12-04", "2027-01-08"])[0]
        self.assertEqual((row["next"], row["time"], row["sort"]), ("Fri, Jan 8, 2027", "8:30 am ET", "2027-01-08"))

    def test_fred_date_wins(self):
        row = table("JOLTS,2027-01-06,,Job Openings,10:00 am,FRED,\n", utc(4, 23), ["2027-01-05"])[0]
        self.assertEqual(row["next"], "Wed, Jan 6, 2027")

    def test_bls_file(self):
        """The dates file: real dates in order, and names that match the calendar's."""
        for name in ("Jobs report (Employment Situation)", "JOLTS (x)"):
            dates = build_site.bls_dates(name)
            self.assertGreaterEqual(len(dates), 12)
            self.assertTrue(all(datetime.strptime(d, "%Y-%m-%d").weekday() < 5 for d in dates))

    def test_next_releases(self):
        rows = table("Jobs report,2027-01-08,,x,8:30 am,FRED,\nJOLTS,,,x,10:00 am,FRED,\n", utc(23, 12))
        self.assertEqual(build_site.next_releases(rows), [{"when": "Fri, Jan 8", "what": "jobs report"}])

    def test_old_file_with_both_dates_passed(self):
        row = table("Claims,2026-12-03,2026-12-10,Claims Report,8:30 am,FRED,\n", utc(20, 12))[0]
        self.assertEqual(row["next"], "date not available")

    def test_order_follows_the_date_shown(self):
        rows = table("Jobs report,2026-12-04,,Employment Situation,8:30 am,FRED,\n"
                     "Claims,2026-12-10,2026-12-17,Claims Report,8:30 am,FRED,\n"
                     "Chicago Fed Labor Market Indicators,2026-12-24,,x,8:30 am,Chicago,\n", utc(5, 12))
        self.assertEqual([r["release"] for r in rows], ["Claims", "Jobs report"])
        self.assertEqual((rows[0]["next"], rows[0]["time"]), ("Thu, Dec 10, 2026", "8:30 am ET"))


if __name__ == "__main__":
    unittest.main()
