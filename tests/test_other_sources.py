"""
The four sources that are not on FRED, and the "collected" catalog status (downloaded, not yet on the site).
Made-up replies, no network.  Run: .venv/bin/python -m unittest discover -s tests -v
"""

import contextlib
import csv
import io
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "fetchers"))
sys.path.insert(0, str(ROOT / "src" / "site"))
sys.path.insert(0, str(ROOT / "src" / "checks"))
import about  # noqa: E402
import build_site  # noqa: E402
import census_ai  # noqa: E402
import data_quality  # noqa: E402
import downloads  # noqa: E402
import fed_ebp  # noqa: E402
import fred_fetcher  # noqa: E402
import nyfed_household_debt as hhdc  # noqa: E402
import nyfed_recession  # noqa: E402
import other_common as oc  # noqa: E402
import other_sources  # noqa: E402
import refresh_plan as rp  # noqa: E402

NOW = datetime(2026, 12, 23, 18, tzinfo=timezone.utc)


def http_error(code):
    reply = requests.Response()
    reply.status_code = code
    return requests.HTTPError(f"{code} Client Error", response=reply)


class Parsers(unittest.TestCase):
    def test_yield_curve_probability_is_dated_by_its_yields(self):
        rows = [["Date", "10 Year Treasury Yield", "Rec_prob", "NBER_Rec"],
                [datetime(2025, 11, 30), 4.1, "", 0.0],
                [datetime(2026, 11, 30), 4.97, 0.25, 0.0], [datetime(2027, 11, 30), "", 0.156895, ""]]
        df = nyfed_recession.parse(rows)
        self.assertEqual(df.values.tolist(), [["2025-11-01", 25.0, "2026-11-01"], ["2026-11-01", 15.6895, "2027-11-01"]])

    def test_yield_curve_file_in_other_units_is_refused(self):
        with self.assertRaises(ValueError):
            nyfed_recession.parse([["Date", "Rec_prob"], [datetime(2027, 11, 30), 15.7]])

    def test_bond_premium(self):
        df = fed_ebp.parse(b"date,gz_spread,ebp,est_prob\n2026-10-01,1.0,-0.25826,0.12068\n2026-11-01,1.1,-0.07229,0.17416\n")
        self.assertEqual(df.values.tolist(), [["2026-10-01", -0.2583, 12.068], ["2026-11-01", -0.0723, 17.416]])

    QUESTION = census_ai.WORDING + " (Examples ...)"
    DATES = [("Smpdt", "Col End", "Publication Date")] + [
        (code, datetime(*end), datetime(*out)) for code, end, out in [
            (202523, (2025, 11, 16), (2025, 11, 20)), (202524, (2025, 11, 30), (2025, 12, 4)),
            (202525, (2025, 12, 14), (2025, 12, 18)), (202526, (2025, 12, 28), (2026, 1, 2))]] + [(None, None, None)]

    def test_census_starts_with_the_new_question(self):
        estimates = [("Question ID", "Question", "Answer ID", "Answer", "202525", "202524", "202523"),
                     ("7", self.QUESTION, "1", "Yes", "17.2%", "17.3%", "9.9%"),
                     ("7", self.QUESTION, "2", "No", "72.0%", "71.6%", "80%"),
                     ("28", "During the next six months, ... any of its business functions", "1", "Yes", "21%", "21%", ".")]
        df, later, question = census_ai.parse(estimates, self.DATES)
        self.assertEqual(df.values.tolist(), [["2025-11-30", 17.3, 202524], ["2025-12-14", 17.2, 202525]])
        self.assertEqual(later, [pd.Timestamp("2026-01-02")])
        self.assertTrue(question.startswith(census_ai.WORDING))

    def test_census_question_gone_is_an_error(self):
        with self.assertRaises(ValueError):
            census_ai.parse([("Question ID", "Question", "Answer ID", "Answer", "202525"),
                             ("7", "Did this business use robots?", "1", "Yes", "17.2%")], self.DATES)

    def test_household_debt_finds_the_table_by_title(self):
        other = [("New Delinquent* Balances by Loan Type ",), (None, "AUTO", "CC"), ("26:Q3", 8.0, 9.0)]
        table = [("New Seriously Delinquent* Balances by Loan Type ",), ("Percent",), ("*90 or more days",),
                 (None, "AUTO", "CC", "MORTGAGE"), ("26:Q2", 2.9, 6.95, 1.5), ("26:Q3", 3.02, 6.87, 1.6), (None,) * 4]
        df = hhdc.parse([other, table])
        self.assertEqual(df.values.tolist(), [["2026-04-01", 6.95, 2.9], ["2026-07-01", 6.87, 3.02]])


class WhenToAsk(unittest.TestCase):
    def log(self, *rows):
        df = pd.DataFrame(rows, columns=["run_utc", "series_id", "status"])
        df["run_utc"] = pd.to_datetime(df.run_utc, utc=True)
        return df

    def ask(self, log, expected=""):
        return oc.may_ask("X", NOW, log, expected)[0]

    def test_expected_dates(self):
        nov = pd.Timestamp("2026-11-01")
        self.assertEqual(oc.monthly_release(nov, 4), date(2027, 1, 7))     # Jan 1 is a holiday, Jan 2-3 a weekend
        self.assertEqual(oc.monthly_release(nov, 2), date(2027, 1, 5))
        self.assertEqual(hhdc.release_after(pd.Period("2026Q3")), date(2027, 2, 9))

    def test_not_before_the_expected_date(self):
        self.assertFalse(self.ask(self.log(), "2027-01-07"))
        self.assertTrue(self.ask(self.log(), "2026-12-23"))
        self.assertTrue(self.ask(self.log()))      # never downloaded

    def test_once_a_day_and_a_week_after_a_refusal(self):
        def ago(**k):
            return NOW - timedelta(**k)
        self.assertFalse(self.ask(self.log((ago(hours=2), "X", "no change"))))
        self.assertTrue(self.ask(self.log((ago(hours=24), "X", "FAILED: 502 Server Error"))))
        self.assertFalse(self.ask(self.log((ago(days=6), "X", "FAILED: 403 Client Error"))))
        self.assertTrue(self.ask(self.log((ago(days=8), "X", "FAILED: 403 Client Error"))))
        self.assertTrue(self.ask(self.log((ago(hours=2), "Y", "no change"))))


class Saving(unittest.TestCase):
    """run() in a temporary folder with a made-up source."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for name, path in {"PROCESSED": self.dir, "VINTAGES": self.dir / "v", "FETCH_LOG": self.dir / "log.csv",
                           "METADATA": self.dir / "meta.csv"}.items():
            p = mock.patch.object(oc, name, path)
            p.start()
            self.addCleanup(p.stop)

    def run_source(self, fetch):
        (self.dir / "log.csv").unlink(missing_ok=True)      # as if a day had passed
        source = SimpleNamespace(SERIES_ID="X", TITLE="t", UNITS="u", PAGE="p", fetch=fetch)
        with contextlib.redirect_stdout(io.StringIO()):
            oc.run(source)
        return pd.read_csv(self.dir / "log.csv").status.iloc[-1] if (self.dir / "log.csv").exists() else "not asked"

    def table(self, *dates):
        return lambda: (pd.DataFrame({"date": dates, "value": range(len(dates))}), date(2020, 1, 1))

    def test_saved_then_unchanged(self):
        self.assertEqual(self.run_source(self.table("2026-01-01")), "updated")
        self.assertEqual(self.run_source(self.table("2026-01-01")), "no change")
        self.assertEqual(len(list((self.dir / "v" / "X").iterdir())), 1)
        self.assertEqual(pd.read_csv(self.dir / "meta.csv").next_release.tolist(), ["2020-01-01"])

    def test_a_shorter_file_never_replaces_good_history(self):
        self.run_source(self.table("2026-01-01", "2026-02-01"))
        self.assertIn("FAILED", self.run_source(self.table("2026-02-01")))
        self.assertEqual(len(pd.read_csv(self.dir / "X.csv")), 2)

    def test_failures_are_logged_and_never_raised(self):
        def refused():
            raise http_error(403)
        self.assertEqual(self.run_source(refused), "FAILED: 403 Client Error")
        self.assertTrue(rp.is_refusal("FAILED: 403 Client Error"))

    def test_missing_quarterly_report_is_not_a_failure(self):
        with mock.patch.object(hhdc, "download", side_effect=http_error(404)), \
                mock.patch.object(hhdc, "stored", return_value=pd.DataFrame({"date": ["2026-07-01"]})):
            self.assertEqual(self.run_source(hhdc.fetch), "no change: the 2026Q4 report is not out yet")
        with mock.patch.object(hhdc, "download", side_effect=http_error(500)):
            self.assertIn("FAILED: 500", self.run_source(hhdc.fetch))


class Collected(unittest.TestCase):
    """Rows with status "collected" are downloaded and checked, but appear nowhere on the site. Rows with status "summary"
    feed the Summary page: downloaded and checked, not offered as files."""

    ROWS = [dict(series_id=s, name=s, source="BLS", fetcher="fred", frequency="monthly", tier="4", license="public",
                 dashboard_page="hiring", status=st) for s, st in (("SHOWN", "active"), ("SUMMARY", "summary"), ("HIDDEN", "collected"))]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.catalog = self.dir / "catalog.csv"
        with open(self.catalog, "w", newline="") as f:
            w = csv.DictWriter(f, self.ROWS[0])
            w.writeheader()
            w.writerows(self.ROWS)

    def test_downloaded_but_not_offered(self):
        pd.DataFrame([dict(series_id="SHOWN", title="t", units="u", seasonal_adjustment="Seasonally Adjusted",
                           last_updated="2026-12-04")]).to_csv(self.dir / "_metadata.csv", index=False)
        with mock.patch.object(fred_fetcher, "CATALOG", self.catalog), \
                mock.patch.object(downloads, "PROCESSED", self.dir), \
                mock.patch.object(downloads, "catalog", return_value={r["series_id"]: r for r in self.ROWS}):
            self.assertEqual(list(fred_fetcher.series_to_fetch()), ["SHOWN", "SUMMARY", "HIDDEN"])
            self.assertEqual([e["id"] for e in downloads.fred_entries()], ["SHOWN"])

    def test_does_not_start_a_refresh_by_itself(self):
        info = {"SHOWN": {"frequency": "Monthly", "release_id": 1},
                "HIDDEN": {"frequency": "Monthly", "release_id": 2, "hidden": True}}
        done = {s: pd.Timestamp("2026-12-03 18:00", tz="UTC") for s in info}
        now = datetime(2026, 12, 7, 18, tzinfo=timezone.utc)
        self.assertEqual(rp.due_series(info, done, {2: "2026-12-07"}, now), [])
        self.assertEqual(rp.due_series(info, done, {1: "2026-12-07", 2: "2026-12-07"}, now), ["SHOWN", "HIDDEN"])

    def test_stale_hidden_series_gives_no_badge(self):
        row = {"series_id": "HIDDEN", "flags": "stale: 200 days old", "status": "WARN", "on_site": "no"}
        with mock.patch.object(build_site, "PROCESSED", self.dir):
            pd.DataFrame([row]).to_csv(self.dir / "series_health.csv", index=False)
            self.assertIsNone(build_site.stale_badge())
            pd.DataFrame([row | {"on_site": "yes"}]).to_csv(self.dir / "series_health.csv", index=False)
            self.assertEqual(build_site.stale_badge()["count"], 1)


class CatalogAgreesWithCode(unittest.TestCase):
    def test_every_other_source_has_a_row_a_check_and_a_link(self):
        ids = {s.SERIES_ID for s in other_sources.SOURCES}
        rows = {r["series_id"]: r for r in data_quality.catalog().values() if r["fetcher"] == "other"}
        self.assertEqual(ids, set(rows))
        self.assertEqual(ids, set(data_quality.OTHER_COLUMNS))
        self.assertEqual(ids, set(about.OTHER_LINKS))

    def test_new_series_can_never_fail_the_refresh(self):
        for r in data_quality.catalog().values():
            if r["status"] in ("collected", "summary"):
                self.assertNotEqual(r["tier"], "1", r["series_id"])


if __name__ == "__main__":
    unittest.main()
