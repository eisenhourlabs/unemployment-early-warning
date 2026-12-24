"""Rules of the quarterly figures (docs/quarterly_rules.md) on small made-up series, and the draft file's promises."""

import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "site"))
import quarterly as qy  # noqa: E402


def months(start, values):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="MS"), dtype=float)


def row(t, q):
    return t[t.quarter == pd.Period(q, "Q")].iloc[0]


class Rules(unittest.TestCase):
    def test_full_quarters_in_points_and_percent(self):
        s = months("2025-01-01", [1, 2, 3, 4, 5, 6])
        r = row(qy.quarterly(s, "M", "average", "diff"), "2025Q2")
        self.assertEqual((r.value, r.qoq_change, r.status, r.qoq_compares), (5, 3, "complete", "full quarters"))
        self.assertAlmostEqual(row(qy.quarterly(s, "M", "average", "pct"), "2025Q2").qoq_change, 150)

    def test_quarter_to_date_uses_the_same_months(self):
        s = months("2025-01-01", [10, 20, 90, 30, 50])          # Apr-May (40) with Jan-Feb (15), not with Jan-Mar (40)
        r = row(qy.quarterly(s, "M", "average", "diff"), "2025Q2")
        self.assertEqual((r.status, r.value, r.qoq_change), ("partial", 40, 25))
        self.assertEqual(r.qoq_compares, "Apr-May with Jan-Feb")

    def test_missing_month_is_a_gap_and_never_filled(self):
        s = months("2025-07-01", [1, 2, 3, None, 5, 7, 8, 9, 10])
        t = qy.quarterly(s, "M", "average", "diff")
        r = row(t, "2025Q4")
        self.assertEqual((r.status, r.value, r.periods_present, r.qoq_change), ("gap", 6, 2, 3.5))
        self.assertIn("Oct 2025", r.note)
        self.assertEqual(row(t, "2026Q1").qoq_compares, "Feb-Mar with Nov-Dec")

    def test_quarter_without_any_figure_keeps_its_row(self):
        s = months("2025-01-01", [1, 1, 1, None, None, None, 4])
        r = row(qy.quarterly(s, "M", "average", "diff"), "2025Q2")
        self.assertEqual((r.status, r.periods_present), ("gap", 0))
        self.assertTrue(pd.isna(r.value))

    def test_quarter_over_but_last_month_late_is_partial(self):
        self.assertEqual(row(qy.quarterly(months("2025-01-01", [1, 2]), "M", "average", "diff"), "2025Q1").status, "partial")

    def test_week_belongs_to_the_quarter_it_ends_in(self):
        weeks = pd.date_range("2026-01-03", "2026-07-04", freq="W-SAT")
        t = qy.quarterly(pd.Series(1.0, index=weeks), "W", "average", "pct")
        self.assertEqual((row(t, "2026Q1").periods_present, row(t, "2026Q2").periods_present), (13, 13))
        self.assertEqual((row(t, "2026Q3").periods_present, row(t, "2026Q3").status), (1, "partial"))

    def test_fourteen_week_quarter(self):
        weeks = pd.date_range("2022-07-02", "2022-12-31", freq="W-SAT")
        t = qy.quarterly(pd.Series(1.0, index=weeks), "W", "average", "pct")
        self.assertEqual([(r.periods_present, r.status) for r in t.itertuples()], [(13, "complete"), (14, "complete")])

    def test_days_compare_the_same_part_and_the_end_value(self):
        days = pd.date_range("2025-01-01", "2025-04-10", freq="D")
        s = pd.Series(range(len(days)), index=days, dtype=float)
        r = row(qy.quarterly(s, "D", "average", "diff"), "2025Q2")
        self.assertEqual((r.qoq_change, r.status), (90, "partial"))
        self.assertEqual(row(qy.quarterly(s, "D", "end", "diff"), "2025Q2").qoq_change, 10)

    def test_quarter_end_measure_to_date_uses_the_same_date_a_year_earlier(self):
        days = pd.date_range("2025-01-01", "2026-02-10", freq="D")
        s = pd.Series(range(len(days)), index=days, dtype=float)
        r = row(qy.quarterly(s, "D", "end", "diff"), "2026Q1")
        self.assertEqual((r.yoy_change, r.yoy_compares), (365, "latest with same date a year earlier"))
        r = row(qy.quarterly(months("2025-01-01", range(1, 15)), "M", "end", "diff"), "2026Q1")
        self.assertEqual((r.yoy_change, r.yoy_compares), (12, "Feb with Feb"))
        self.assertEqual((r.qoq_change, r.qoq_compares), (2, "latest with quarter end"))

    def test_not_seasonally_adjusted_has_no_qoq(self):
        r = row(qy.quarterly(months("2025-01-01", range(1, 16)), "M", "average", "pct", "not seasonally adjusted"), "2026Q1")
        self.assertTrue(pd.isna(r.qoq_change) and not pd.isna(r.yoy_change))

    def test_percent_from_zero_or_below_is_blank(self):
        self.assertTrue(pd.isna(row(qy.quarterly(months("2025-01-01", [-1] * 3 + [2] * 3), "M", "average", "pct"), "2025Q2").qoq_change))

    def test_estimated_and_preliminary_weeks_are_counted(self):
        weeks = pd.date_range("2026-01-03", periods=4, freq="W-SAT")
        src = pd.Series(["ETA 539", "news release, revised", "news release, advance", qy.is_estimate.__globals__["ESTIMATE_SOURCE"]], index=weeks)
        r = qy.quarterly(pd.Series(1.0, index=weeks), "W", "average", "pct", sources=src).iloc[0]
        self.assertEqual((r.preliminary_periods, r.estimated_periods), (2, 1))


class File(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = qy.build_table()

    def test_licences_columns_and_unique_rows(self):
        cat = pd.read_csv(ROOT / "config" / "series_catalog.csv", dtype=str).set_index("series_id")
        ms = qy.measures()
        self.assertEqual(set(self.d.measure_id), set(ms[ms.in_file == "yes"].measure_id))
        self.assertNotIn("UMCSENT", set(self.d.measure_id))
        for sid in set(ms[ms.in_file == "yes"].series_id) - {"labor_flows_monthly"}:
            self.assertIn(cat.loc[sid].license, ("public", "attribution-required"), sid)
            if cat.loc[sid].license == "attribution-required":
                self.assertTrue((qy.measures().set_index("series_id").loc[[sid]].credit != "").all(), sid)
        self.assertEqual(list(self.d.columns), qy.COLUMNS)
        self.assertEqual([c for c, _ in qy.COLUMN_HELP], qy.COLUMNS)
        self.assertFalse(self.d.duplicated(["measure_id", "quarter"]).any())
        self.assertNotIn("footprint", " ".join(self.d.measure.unique()).lower())

    def test_first_figures_are_never_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            keep, qy.FIRST = qy.FIRST, Path(tmp) / "first.csv"
            try:
                qy.record_first(self.d)
                before = qy.FIRST.read_bytes()
                changed = self.d.copy()
                changed["value"] = changed.value + 1
                self.assertEqual(len(qy.record_first(changed)), 0)
                self.assertEqual(qy.FIRST.read_bytes(), before)
            finally:
                qy.FIRST = keep

    def test_same_data_same_bytes(self):
        small = self.d[self.d.quarter >= "2024Q1"]
        with tempfile.TemporaryDirectory() as tmp:
            for n in ("a", "b"):
                qy.write_files(Path(tmp) / n, small)
            for f in ("quarterly.csv", "quarterly.xlsx"):
                self.assertEqual((Path(tmp) / "a" / f).read_bytes(), (Path(tmp) / "b" / f).read_bytes())


class Labels(unittest.TestCase):
    """Shutdown estimates, a refused DOL file and missing months stay visible in the file and the table."""

    def table(self, estimates=None, delay=0, note=None):
        import common
        with mock.patch.object(common, "_EST", estimates if estimates is not None else common.estimates()), \
                mock.patch.object(common.fallback, "preview_delay", lambda: delay), \
                mock.patch.object(qy, "dol_note", lambda source, what: note):
            return qy.build_table()

    def test_estimated_weeks_are_counted_and_said(self):
        weeks = sorted(pd.read_csv(ROOT / "data" / "processed" / "ICSA.csv", parse_dates=["date"]).date)[-2:]
        est = pd.DataFrame([{"measure": "ic", "week_ended": w, "estimate_sa": 200000.0, "estimate_nsa": 210000.0,
                             "areas_reported": 50} for w in weeks])
        d = self.table(est, delay=2)
        mine = d[d.measure_id == "ICSA"]
        self.assertEqual(mine.estimated_periods.sum(), 2)
        self.assertEqual(d[d.measure_id == "IC_RATE"].estimated_periods.sum(), 2)
        page = qy.page_table(d)
        self.assertTrue(any("estimated from state filings" in n for n in page["notes"]))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(qy, "FIRST", Path(tmp) / "f.csv"):
            qy.record_first(d)
            first = pd.read_csv(Path(tmp) / "f.csv")
            newest = mine[mine.estimated_periods > 0].quarter.max()
            self.assertNotIn(newest, set(first[first.measure_id == "ICSA"].quarter))

    def test_a_refused_file_is_noted_on_its_newest_quarter(self):
        d = self.table(note="Exhaustion rate: last updated Dec 16, 2026.")
        for mid in ("EXHAUSTION", "WEEKS_PAID", "WEEKS_ENTITLED"):
            self.assertIn("last updated", d[d.measure_id == mid].note.iloc[-1])
        self.assertFalse(d[d.measure_id == "UNRATE"].note.str.contains("last updated").any())

    def test_table_marks_narrowed_comparisons(self):
        d = self.table()
        rows = {r["id"]: r for g in qy.page_table(d)["groups"] for r in g["rows"]}
        self.assertEqual(len(rows), 12)
        for r in rows.values():
            for c in r["cells"][3:] + (r["sofar"] or [])[1:]:
                self.assertEqual(c["text"].endswith("*"), bool(c["small"]), r["id"])


class Compare(unittest.TestCase):
    def test_low_rule(self):
        import compare
        ix = pd.date_range("1999-01-01", "2024-12-01", freq="MS")
        ur, rec = pd.Series(5.0, index=ix), pd.Series(0, index=ix)
        for a, b in (("1999-01", "1999-02"), ("2001-04", "2001-11"), ("2008-01", "2009-06"), ("2020-03", "2020-04")):
            rec[a:b] = 1
        ur["2000-05":"2000-09"] = 4.0
        ur["2023-01":"2023-03"] = 3.0
        eps = compare.episodes(ur, rec)
        self.assertEqual(str(eps["2001"]["low"])[:7], "2000-09")         # tie of Jul, Aug, Sep: the latest
        self.assertEqual(str(eps["2001"]["recession"])[:7], "2001-04")
        self.assertEqual(str(eps["Today"]["low"])[:7], "2023-03")
        self.assertIsNone(eps["Today"]["recession"])

    def test_unfinished_month_of_claims_is_left_out(self):
        import compare
        weeks = pd.date_range("2026-10-03", "2026-12-12", freq="W-SAT")
        self.assertEqual(str(compare.by_month(pd.Series(1.0, index=weeks)).index[-1])[:7], "2026-11")


if __name__ == "__main__":
    unittest.main()
