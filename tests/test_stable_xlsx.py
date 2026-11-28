"""
Tests for stable Excel downloads. Run them with:
    python -m unittest discover -s tests -v

Each publish stores every changed file again in the cf-pages branch, so an XLSX file must be identical when its data
is identical. What these tests check:
  1. Saving the same sheets twice, a few seconds apart, gives identical bytes, and the file still opens.
  2. No save time is left inside the file.
  3. The About sheet shows the latest date in the data and no build time; for DOL files it does not change when only
     the day we last checked DOL changes.
"""

import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "site"))
import downloads  # noqa: E402

DATA = pd.DataFrame({"week_ended": ["2026-11-07", "2026-11-14"], "initial_claims": [220000, 215000]})
SHEETS = [("Data", DATA), ("About", [["Unemployment Watch download", "test"]])]


def entry(kind: str, updated: str) -> dict:
    return {"kind": kind, "id": "x", "title": "X", "source": "DOL", "source_url": "https://example.org",
            "frequency": "weekly", "units": "Number", "sa": "NSA", "updated": updated, "csv": "data/dol/x.csv"}


class TestStableXlsx(unittest.TestCase):
    def test_same_data_gives_identical_files(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / "a.xlsx", Path(folder) / "b.xlsx"
            downloads.write_xlsx(first, SHEETS)
            time.sleep(2.1)      # zip times have 2-second steps, so any leftover save time would now differ
            downloads.write_xlsx(second, SHEETS)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            book = load_workbook(first, read_only=True)
            self.assertEqual(book.sheetnames, ["Data", "About"])
            rows = list(book["Data"].iter_rows(values_only=True))
            self.assertEqual(rows[0], ("week_ended", "initial_claims"))
            self.assertEqual(rows[2][1], 215000)
            book.close()

    def test_no_save_time_inside(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.xlsx"
            downloads.write_xlsx(path, SHEETS)
            with zipfile.ZipFile(path) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual({i.date_time for i in z.infolist()}, {downloads.ZIP_TIME})
                properties = z.read("docProps/core.xml")
            self.assertNotIn(b"dcterms:created", properties)
            self.assertNotIn(b"dcterms:modified", properties)
            self.assertIn(b"openpyxl", properties)       # the rest of the properties are still there

    def test_about_sheet_dates(self):
        monday = downloads.about_sheet(entry("DOL", "2026-11-16"), DATA)
        tuesday = downloads.about_sheet(entry("DOL", "2026-11-17"), DATA)
        self.assertEqual(monday, tuesday)
        self.assertIn(["Latest date in file", "2026-11-14"], monday)
        fred = downloads.about_sheet(entry("FRED", "2026-11-16"), DATA)
        self.assertIn(["Source last updated", "2026-11-16"], fred)
        self.assertNotIn("File built", str(monday) + str(fred))

    def test_latest_date_row(self):
        self.assertEqual(downloads.latest_date_row(pd.DataFrame({"asof": ["2026-11-08", "2026-11-12"]})),
                         [["Latest date in file", "2026-11-12"]])
        self.assertEqual(downloads.latest_date_row(pd.DataFrame({"value": [1]})), [])


if __name__ == "__main__":
    unittest.main()
