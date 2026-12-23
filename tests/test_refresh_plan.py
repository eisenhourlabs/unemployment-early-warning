"""
When data is requested: FRED by release date, DOL once a week and never again after a refusal.
Made-up download logs, no network.  Run: .venv/bin/python -m unittest discover -s tests -v
"""

import contextlib
import io
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "fetchers"))
sys.path.insert(0, str(ROOT / "src" / "site"))
import common  # noqa: E402
import dol_common  # noqa: E402
import dol_state  # noqa: E402
import fred_fetcher  # noqa: E402
import refresh_plan as rp  # noqa: E402

REFUSED = "FAILED: 403 Client Error: Forbidden for url: https://example"


def utc(month, day, hour=18, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=timezone.utc)


def log(*rows):
    df = pd.DataFrame(rows, columns=["run_utc", "series_id", "status"])
    df["run_utc"] = pd.to_datetime(df.run_utc, utc=True)
    return df


class Thursdays(unittest.TestCase):
    def test_release_time_in_winter_and_summer(self):
        # 8:30 am Eastern = 13:30 UTC in December, 12:30 UTC in July. Dec 10 and Jul 9, 2026 are Thursdays.
        self.assertEqual(rp.last_thursday(utc(12, 10, 13, 29)).day, 3)
        self.assertEqual(rp.last_thursday(utc(12, 10, 13, 30)).day, 10)
        self.assertEqual(rp.last_thursday(utc(7, 9, 12, 30)).day, 9)
        self.assertEqual(rp.last_thursday(utc(12, 16)).day, 10)

    def test_third_thursday(self):
        self.assertEqual(rp.last_third_thursday(utc(12, 16)).date().isoformat(), "2026-11-19")
        self.assertEqual(rp.last_third_thursday(utc(12, 18)).date().isoformat(), "2026-12-17")


class AskingDol(unittest.TestCase):
    def ask(self, sid, now, *rows):
        return rp.may_ask_dol(log(*rows), sid, now)[0]

    def test_weekly_file_once_per_thursday(self):
        done = (utc(12, 10), "DOL_AR539", "updated: 5 rows")
        self.assertFalse(self.ask("DOL_AR539", utc(12, 11), done))
        self.assertFalse(self.ask("DOL_AR539", utc(12, 16), done))
        self.assertTrue(self.ask("DOL_AR539", utc(12, 17), done))

    def test_a_dropped_thursday_run_is_made_up_on_friday(self):
        self.assertTrue(self.ask("DOL_AR539", utc(12, 11), (utc(12, 3), "DOL_AR539", "updated: 5 rows")))

    def test_one_refusal_stops_every_file_until_the_next_thursday(self):
        no = (utc(12, 10), "DOL_ETA539_NATIONAL", REFUSED)
        for sid in rp.DOL_SOURCES:
            self.assertFalse(self.ask(sid, utc(12, 10, 19), no), sid)
            self.assertFalse(self.ask(sid, utc(12, 16), no), sid)
            self.assertTrue(self.ask(sid, utc(12, 17), no), sid)

    def test_what_counts_as_a_refusal(self):
        self.assertTrue(rp.is_refusal(REFUSED))
        self.assertTrue(rp.is_refusal("FAILED: 429 Client Error: Too Many Requests"))
        self.assertFalse(rp.is_refusal("FAILED: 502 Server Error"))
        self.assertFalse(rp.is_refusal("updated: 40312 rows"))

    def test_server_error_may_be_tried_again_next_day(self):
        self.assertTrue(self.ask("DOL_AR539", utc(12, 11), (utc(12, 10), "DOL_AR539", "FAILED: 502 Server Error")))

    def test_monthly_file_once_a_month(self):
        done = (utc(11, 19), "DOL_AR5159", "updated: 5 rows")
        self.assertFalse(self.ask("DOL_AR5159", utc(12, 10), done))
        self.assertTrue(self.ask("DOL_AR5159", utc(12, 17), done))


class Refusals(unittest.TestCase):
    def requests_made(self, status):
        reply = requests.Response()
        reply.status_code = status
        with mock.patch.object(dol_common.requests, "get", return_value=reply) as get, \
                mock.patch.object(dol_common.time, "sleep"), self.assertRaises(requests.HTTPError):
            dol_common.download("https://example")
        return get.call_count

    def test_a_refusal_is_not_retried_but_a_server_error_is(self):
        self.assertEqual(self.requests_made(403), 1)
        self.assertEqual(self.requests_made(429), 1)
        self.assertEqual(self.requests_made(502), 3)

    def test_run_fails_only_after_three_weeks(self):
        for days, code in ((2, 0), (20, 0), (22, 1)):
            t = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days, hours=1)
            with mock.patch.object(rp, "read_log", return_value=log((t, "DOL_AR539", "updated: 5 rows"))), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(dol_common.failure_code("DOL_AR539"), code, days)

    def test_state_script_stops_after_the_first_refusal(self):
        rows = []
        real = rp.may_ask_dol
        with mock.patch.object(dol_state, "fetch_report", side_effect=RuntimeError(REFUSED[8:])) as fetch, \
                mock.patch.object(dol_state, "log_fetch",
                                  side_effect=lambda s, m: rows.append((datetime.now(timezone.utc), s, m))), \
                mock.patch.object(dol_state, "failure_code", return_value=0), \
                mock.patch.object(rp, "read_log", side_effect=lambda p: log(*rows)), \
                mock.patch.object(rp, "may_ask_dol", side_effect=real), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dol_state.main(), 0)
        self.assertEqual(fetch.call_count, 1)


class FredDue(unittest.TestCase):
    SERIES = {"UNRATE": {"frequency": "Monthly", "release_id": 50}, "JTSJOL": {"frequency": "Monthly", "release_id": 192},
              "T10Y3M": {"frequency": "Daily", "release_id": 18}, "NEWONE": {"frequency": "", "release_id": None}}

    def due(self, now, releases, last=utc(12, 3)):
        ok = {s: pd.Timestamp(last) for s in self.SERIES}
        return rp.due_series(self.SERIES, ok, releases, now)

    def test_nothing_new_means_nothing_to_do(self):
        self.assertEqual(self.due(utc(12, 7), {50: "2026-11-06", 192: "2026-12-01"}), [])

    def test_a_daily_series_alone_does_not_start_a_refresh(self):
        self.assertEqual(self.due(utc(12, 7), {18: "2026-12-07"}), [])

    def test_jobs_report_day(self):
        self.assertEqual(self.due(utc(12, 4), {50: "2026-12-04", 192: "2026-12-01"}), ["UNRATE", "T10Y3M"])

    def test_released_later_on_the_day_of_the_last_download(self):
        self.assertIn("UNRATE", self.due(utc(12, 7), {50: "2026-12-03"}))

    def test_thursday_refreshes_everything_and_a_missed_one_is_made_up(self):
        self.assertEqual(len(self.due(utc(12, 10), {})), 4)
        self.assertEqual(len(self.due(utc(12, 11), {})), 4)

    def test_never_downloaded_is_due(self):
        ok = {s: pd.Timestamp(utc(12, 3)) for s in self.SERIES if s != "NEWONE"}
        self.assertIn("NEWONE", rp.due_series(self.SERIES, ok, {}, utc(12, 7)))

    def test_one_failure_in_a_short_list_does_not_fail_the_run(self):
        failed = pd.DataFrame([{"series_id": "PERMIT", "status": "FAILED: x"}])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fred_fetcher.run_verdict(failed, 3, {"PERMIT": "2"}), 0)
            self.assertEqual(fred_fetcher.run_verdict(failed, 3, {"PERMIT": "1"}), 1)


class SiteNote(unittest.TestCase):
    NOW = pd.Timestamp(utc(12, 28))

    def note(self, *rows):
        return common.dol_note("DOL_AR5159", log=log(*rows), now=self.NOW)

    def test_shown_with_the_date_of_the_last_good_download(self):
        text = self.note((utc(12, 15), "DOL_AR5159", "updated: 5 rows"), (utc(12, 23), "DOL_AR5159", REFUSED))
        self.assertIn("Dec 15, 2026", text)

    def test_silent_when_all_is_well_or_the_trouble_is_new(self):
        ok = (utc(12, 17), "DOL_AR5159", "updated: 5 rows")
        self.assertIsNone(self.note(ok))
        self.assertIsNone(self.note((utc(12, 23), "DOL_AR5159", "updated: 5 rows"), (utc(12, 24), "DOL_AR5159", REFUSED)))

    def test_a_refusal_of_another_file_counts(self):
        self.assertIsNotNone(self.note((utc(12, 15), "DOL_AR5159", "updated: 5 rows"), (utc(12, 24), "DOL_AR539", REFUSED)))


if __name__ == "__main__":
    unittest.main()
