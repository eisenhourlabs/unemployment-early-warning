"""
Tests for the four pages of redesign stage 6 (Hiring, Recession & Fed, Economy & Credit, AI & Work). Run them with:
    python -m unittest discover -s tests -v
What these tests check:
  1. A page's status is the Summary tile's status, for every word the rules can give.
  2. The gauge record: every number in the sentences comes from data/model/gauge_record.csv, and the false-alarm counts
     agree with the replay behind the status.
  3. A measure can be on several charts, and a chart gets its measures in its own drawing order.
  4. Licences: nothing that may not be shared is offered; the New York Fed files carry their credit; later series come
     after the earlier columns of the side-by-side files.
  5. Old addresses: each row of config/moved_pages.csv leads to a page in the menu, and every series has a page name.
  6. AI & Work: the caution is there, and no text says AI caused job losses.
"""

import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "site"))
import ai_work  # noqa: E402
import build_site  # noqa: E402
import downloads  # noqa: E402
import economy  # noqa: E402
import hiring  # noqa: E402
import quarterly  # noqa: E402
import recession  # noqa: E402
import status_rules as rules  # noqa: E402
import summary  # noqa: E402

NOW = datetime.now(timezone.utc)


class TestStatus(unittest.TestCase):
    def test_page_and_tile_agree(self):
        _, st = summary.today_statuses(NOW)
        for module, key in ((hiring, "hiring"), (recession, "risk"), (economy, "credit")):
            card = module.status_card(NOW)
            self.assertEqual((card["word"], card["colour"]), (st[key]["word"], st[key]["colour"]))

    def test_every_word_has_its_text(self):
        source = (ROOT / "src" / "site" / "status_rules.py").read_text(encoding="utf-8")
        for name, meaning in (("hiring_status", hiring.MEANING), ("credit_status", economy.MEANING)):
            body = source.split(f"def {name}")[1].split("\ndef ")[0]
            words = set(re.findall(r'word, colour = "([^"]+)"', body))
            self.assertTrue(words)
            self.assertEqual(words - set(meaning), set())
        self.assertIn(rules.NO_DATA["word"], economy.MEANING)


class TestGauges(unittest.TestCase):
    def test_record_matches_the_replay(self):
        table = pd.read_csv(summary.MODEL / "gauge_record.csv").set_index("gauge")
        replay = pd.read_csv(summary.MODEL / "summary_replay.csv", dtype=str, keep_default_na=False)
        text = recession.gauge_records()
        self.assertEqual(set(table.index), set(summary.GAUGE_TEXT))
        for key, row in table.iterrows():
            on = replay[replay.risk_on.str.split().map(lambda names: key in names)]
            self.assertEqual(int((on.rec_within_12 == "False").sum()), row.false_alarms)
            self.assertIn(f"{row.false_alarms} of its {row.months_on} warning months", text[key])

    def test_fed_table(self):
        fed = recession.fed_table()
        self.assertTrue(all(len(cells) == len(fed["years"]) for _, cells in fed["rows"]))
        self.assertRegex(fed["target"], r"\d\.\d\d% to \d\.\d\d%, in effect since \w{3} \d+, \d{4}, when it (rose|fell) by \d\.\d\d point")


class TestSwitch(unittest.TestCase):
    def test_several_charts_and_drawing_order(self):
        ids = quarterly.measures().set_index("measure_id").chart
        self.assertIn(";", ids["JTSHIR"])
        rows = [{"measure_id": m, "quarter": "2026Q3", "value": 1.0, "qoq_change": 0.1, "yoy_change": 0.2, "status": "complete", "periods": "x",
                 "qoq_compares": "full quarters", "yoy_compares": "full quarters", "basis": "average of months"} for m in ("JTSHIR", "JTSQUR", "JTSLDR")]
        charts = [{"id": "hiring-flows", "measures": ["JTSHIR", "JTSQUR", "JTSLDR"]}, {"id": "jolts-hires"}, {"id": "payrolls"}]
        self.assertEqual(quarterly.add_to_charts(charts, pd.DataFrame(rows)), 2)
        self.assertEqual([s["id"] for s in charts[0]["quarterly"]["series"]], ["JTSHIR", "JTSQUR", "JTSLDR"])
        self.assertEqual([s["id"] for s in charts[1]["quarterly"]["series"]], ["JTSHIR"])


class TestLicences(unittest.TestCase):
    def test_only_what_may_be_shared(self):
        cat = downloads.catalog()
        offered = {e["id"] for e in downloads.fred_entries() + downloads.other_entries()}
        self.assertFalse(offered & {"GDPNOW", "UMCSENT", "CENSUS_AI_USE", "UNRATEMD", "FEDTARMD"})
        self.assertTrue({"NYFED_RECPROB", "NYFED_HHDC", "FED_EBP"} <= offered)
        for e in downloads.other_entries():
            if cat[e["id"]]["license"] == "attribution-required":
                self.assertRegex(e["citation"], "New York")
                self.assertIn("Terms of Use", e["citation"])

    def test_later_series_are_active_and_listed_once(self):
        shown = {e["id"] for e in downloads.fred_entries()}
        self.assertEqual(len(downloads.ADDED_LATER), len(set(downloads.ADDED_LATER)))
        self.assertEqual(set(downloads.ADDED_LATER) - shown, set())


class TestAddresses(unittest.TestCase):
    def test_old_addresses_lead_to_menu_pages(self):
        menu = {href for _, _, _, href in build_site.NAV}
        moved = build_site.moved_pages()
        self.assertEqual(set(moved.old_page), set(build_site.MOVED))
        self.assertFalse(set(moved.old_page) & menu)
        self.assertEqual(set(moved.new.str.split("#").str[0]) - menu, set())
        self.assertFalse(moved.duplicated(["old_page", "section"]).any())
        for _, rows in moved.groupby("old_page"):
            self.assertIn("", set(rows.section))                                     # the page itself
        self.assertTrue(moved[moved.section != ""].new.str.contains("#").all())      # the # part is not lost as a comment

    def test_every_series_has_a_page_name(self):
        self.assertEqual({r["dashboard_page"] for r in downloads.catalog().values()} - set(downloads.PAGE_LABELS), set())


class TestAiPage(unittest.TestCase):
    def test_caution_and_no_blame(self):
        page = ai_work.build(NOW)
        self.assertIn("none of these charts shows a cause", page["caution"]["text"])
        words = " ".join([page["intro"], page["caution"]["text"]] + [c[k] for c in page["charts"] for k in ("title", "why", "footer")]).lower()
        for claim in ("caused by ai", "because of ai", "due to ai", "ai has cut", "ai is replacing", "lost to ai"):
            self.assertNotIn(claim, words)
        self.assertFalse(page["charts"][0]["downloadable"])


if __name__ == "__main__":
    unittest.main()
