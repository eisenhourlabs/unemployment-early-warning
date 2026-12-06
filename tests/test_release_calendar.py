"""
The "Next releases" table: a release that is already out is not shown as the next one, and a missing date says why.
Run:  .venv/bin/python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "site"))
import build_site  # noqa: E402

HEADER = "release,next_date,following_date,detail,time_et,schedule_source,source_url\n"


def utc(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def table(rows: str, built: datetime) -> list[dict]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "release_calendar.csv"
        path.write_text(HEADER + rows, encoding="utf-8")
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
