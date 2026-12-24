"""
Tests for the Summary page (redesign stage 4) and the pieces of the old front page that moved to other pages.
Run them with:
    python -m unittest discover -s tests -v

Everything here uses made-up data, so the results do not depend on this week's figures.

What they check:
  Rules       the three new status rules (job losses, recession gauges, consumer credit) at and around their thresholds,
              old figures giving "No recent data", and the "better / worse / little changed" words;
  Sentence    the opening sentence for every combination of status words;
  Tiles       the figure shown always matches the reason for the status; a month's change in status words;
  Watch       "What to watch" (Outlook): warning levels and order;
  Survey      the stage 2 duration and hiring rules, unchanged;
  WhatChanged "What changed this week" (Job Losses).
"""

import sys
import unittest
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "site"))
import overview  # noqa: E402
import status_rules as rules  # noqa: E402
import summary  # noqa: E402

WEEKS = pd.date_range("2024-01-06", periods=120, freq="W-SAT")


def claims_table(ic4_last=200_000.0, cc4_now=1_700_000.0, cc4_year_ago=1_900_000.0) -> pd.DataFrame:
    """Made-up weekly claims: a flat 4-week average of 200,000 with a small wiggle, the last week set to ic4_last;
    continuing claims' 4-week average cc4_year_ago 52 weeks before the end and cc4_now at the end."""
    rng = np.random.default_rng(1)
    ic4 = 200_000 + rng.normal(0, 2_000, len(WEEKS)).round()
    ic4[:-1] = np.maximum(ic4[:-1], 200_000)      # the low of the previous 52 weeks is exactly 200,000
    ic4[-1] = ic4_last
    cc4 = np.full(len(WEEKS), cc4_now)
    cc4[-53] = cc4_year_ago
    return pd.DataFrame({"week_ended": WEEKS, "ic_sa_4wk": ic4, "cc_sa_4wk": cc4,
                         "source_initial": "ETA 539", "source_continued": "ETA 539"})


UR = pd.Series([4.1] * 24, index=pd.date_range("2024-11-01", periods=24, freq="MS"))

MONTHS = pd.date_range("2024-10-01", periods=25, freq="MS")      # to Oct 2026


def jobs(monthly_change=150.0, hires=3.8, median_rise=0.0, long_rise=0.0) -> dict:
    """Made-up payrolls (thousands), hires rate, median weeks and 27+ week share; the rises are over the last year."""
    late = np.arange(25) >= 20
    return {"PAYEMS": pd.Series(150_000 + monthly_change * np.arange(25), index=MONTHS),
            "JTSHIR": pd.Series(hires, index=MONTHS), "UEMPMED": pd.Series(10 + median_rise * late, index=MONTHS),
            "LNS13025703": pd.Series(22 + long_rise * late, index=MONTHS)}


JOBS = jobs()


def live(v_sahm=0.0, v_ic=0.0, v_cc=-0.10, colour="green", text="2%", event=None) -> dict:
    """A minimal live_latest.json with only the fields the panel reads."""
    out = {
        "asof": "2026-11-12", "run_at": "2026-11-12 21:00 UTC",
        "inputs": {"initial_claims_week": f"{WEEKS[-1]:%Y-%m-%d}", "continuing_claims_week": f"{WEEKS[-1]:%Y-%m-%d}",
                   "unemployment_month": "2026-10-01"},
        "triggers": {"rows": [{"id": "sahm", "value": v_sahm, "colour": "green"},
                              {"id": "claims_vs_low", "value": v_ic, "colour": "green"},
                              {"id": "cont_claims_yoy", "value": v_cc, "colour": "green"}]},
        "score": {"colour": colour, "display": {"6": {"text": text, "words": False}}, "base_rates": {"6": 0.153},
                  "contributions": [{"input": "temp_help", "contribution": 0.29,
                                     "sentence": "Temporary-help jobs grew only 1.4% over six months"},
                                    {"input": "claims_low", "contribution": -1.0, "sentence": "New claims are low"}],
                  "drivers": [], "previous": {"display": {"text": text}, "colour": colour}, "change_pt": 0.1,
                  "first_live_run": False, "live_runs": 3},
    }
    if event:
        out["event_state"] = event
    return out


def weekly(last_rise: float, level: float = 1.0) -> tuple[pd.Series, pd.Series]:
    """Claims: flat at 200,000 for 10+ years, the last week `last_rise` above; the claims rate ends at a chosen place."""
    weeks = pd.date_range("2015-01-03", periods=600, freq="W-SAT")
    claims = pd.Series(200_000.0, index=weeks)
    claims.iloc[-1] *= 1 + last_rise
    rate = pd.Series(np.linspace(1, 2, 600), index=weeks)
    rate.iloc[-1] = rate.iloc[-520:].quantile(level)
    return claims, rate


QUARTERS = pd.date_range("2010-01-01", periods=60, freq="QS")
NOW = QUARTERS[-1] + pd.Timedelta(days=150)


def credit(*changes) -> dict:
    """Three late-payment measures: level 2 until a year ago (after a higher past), then a change on the year."""
    out = {}
    for key, change in zip(rules.CREDIT_MAX_AGE, changes):
        s = pd.Series(np.linspace(5, 2, 60), index=QUARTERS)
        s.iloc[-5:] = 2.0
        s.iloc[-1] = 2.0 * (1 + change)
        out[key] = s
    return out


def gauges(**last) -> dict:
    """The four gauges, calm unless given: three monthly values each."""
    calm = {"yield_curve": 10, "bond_market": 10, "current_data": 1, "sahm": 0.0}
    months = pd.date_range("2026-08-01", periods=4, freq="MS")
    return {k: pd.Series([calm[k]] + (last[k] if isinstance(last.get(k), list) else [last.get(k, calm[k])] * 3),
                         index=months, dtype=float) for k in calm}


class Rules(unittest.TestCase):
    def test_job_losses(self):
        word = lambda rise, level: rules.job_loss_status(*weekly(rise, level), "2026-07-01")["word"]
        self.assertEqual([word(0.25, 0.1), word(0.24, 0.1), word(0.151, 0.1), word(0.149, 0.9), word(0, 0.6), word(0, 0.3)],
                         ["Jumping", "Rising", "Rising", "High", "Normal", "Low"])
        self.assertEqual(rules.job_loss_status(*weekly(0), "2027-01-01")["word"], "No recent data")

    def test_gauges_counted(self):
        today = "2026-12-23"
        r = lambda **k: rules.recession_status(gauges(**k), today)
        self.assertEqual((r()["word"], r()["colour"]), ("Quiet", "green"))
        one = r(yield_curve=30)
        self.assertEqual((one["word"], one["colour"], one["on"]), ("One gauge on", "neutral", ["yield_curve"]))
        two = r(yield_curve=30, sahm=0.5)
        self.assertEqual((two["word"], two["colour"], len(two["on"])), ("Warning", "red", 2))
        self.assertEqual(r(yield_curve=29.9, bond_market=49.9, sahm=0.49)["on"], [])

    def test_current_data_gauge_needs_three_months(self):
        r = lambda v: rules.recession_status(gauges(current_data=v), "2026-12-23")["on"]
        self.assertEqual(r([81, 81, 81]), ["current_data"])
        self.assertEqual(r([79, 99, 99]), [])
        self.assertEqual(r([80, 80, 80]), [])                              # above 80, not at 80

    def test_old_gauges_are_left_out(self):
        r = rules.recession_status(gauges(), "2027-12-23")
        self.assertEqual((r["word"], r["usable"], len(r["old"])), ("No recent data", [], 4))

    def test_consumer_credit(self):
        word = lambda *c: rules.credit_status(credit(*c), NOW)["word"]
        self.assertEqual([word(.21, .21, 0), word(.21, .11, 0), word(.11, .11, -.3), word(.21, 0, 0), word(-.11, -.11, 0), word(0, 0, 0)],
                         ["Worsening fast", "Worsening", "Worsening", "Steady", "Improving", "Steady"])
        self.assertEqual(rules.credit_status(credit(0, 0, 0), "2029-01-01")["word"], "No recent data")

    def test_consumer_credit_high(self):
        rising = {k: pd.Series(np.linspace(2, 2.5, 60), index=QUARTERS) for k in rules.CREDIT_MAX_AGE}
        self.assertEqual(rules.credit_status(rising, NOW)["word"], "High")

    def test_direction(self):
        self.assertEqual(rules.direction(None, 1, "gauges"), "not available")
        self.assertEqual(rules.direction(2, 1, "gauges"), "worse")
        self.assertEqual(rules.direction(1, 1, "gauges"), "little changed")
        step = rules.STEP["payrolls"]
        self.assertEqual(rules.direction(100 + step, 100, "payrolls", higher_is_worse=False), "better")
        self.assertEqual(rules.direction(100 - step, 100, "payrolls", higher_is_worse=False), "worse")
        self.assertEqual(rules.direction(100 + step * 0.99, 100, "payrolls", higher_is_worse=False), "little changed")


def st(jobs="Low", hiring="Solid", time="Steady", on=(), credit="Steady") -> dict:
    colour = {"Low": "green", "Normal": "green", "Rising": "amber", "Jumping": "red", "High": "amber", "No recent data": "none",
              "Solid": "green", "Slow": "amber", "Shrinking": "red", "Steady": "green", "Shortening": "green",
              "Claims steady": "green", "Lengthening": "amber", "Lengthening fast": "red", "Claims rising": "amber",
              "Claims rising fast": "red"}
    say = lambda w: {"word": w, "colour": colour.get(w, "amber")}
    return {"jobs": say(jobs), "hiring": say(hiring), "time": say(time), "credit": say(credit),
            "risk": {"word": "", "colour": "", "on": list(on), "usable": [1, 2, 3, 4]}}


class Sentence(unittest.TestCase):
    def test_examples(self):
        for status, want in (
                (st(), "Layoffs are low, hiring is solid and time out of work is steady."),
                (st(hiring="Slow", time="Lengthening fast"),
                 "Layoffs are low, but hiring is slow and people are taking longer to find work."),
                (st("Jumping"), "Layoffs are rising fast, but hiring is solid."),
                (st("High", "Slow"), "Layoffs are high but no longer rising, and hiring is slow."),
                (st("No recent data"), "Hiring is solid and time out of work is steady."),
                (st(on=[1, 2], credit="Worsening"), "Layoffs are low, hiring is solid and time out of work is steady. More "
                 "borrowers are falling behind on payments. 2 of 4 recession gauges are at a warning level.")):
            self.assertEqual(summary.sentence(status), want)

    def test_every_combination(self):
        """Every combination gives one plain sentence that starts with a capital, ends with one full stop, has at most one
        "but", never calls time out of work steady beside bad news, and never hides a bad status."""
        for j, h, t in product([*summary.JOBS_CLAUSE, "No recent data"], summary.HIRING_CLAUSE, summary.TIME_CLAUSE):
            status = st(j, h, t)
            text = summary.sentence(status)
            self.assertTrue(text[0].isupper() and text.endswith(".") and ".." not in text and "None" not in text, text)
            self.assertLessEqual(text.count(" but "), 1, text)
            for key, clauses in (("jobs", summary.JOBS_CLAUSE), ("hiring", summary.HIRING_CLAUSE), ("time", summary.TIME_CLAUSE)):
                if status[key]["colour"] in ("amber", "red"):
                    self.assertIn(clauses[status[key]["word"]], text.lower())
            self.assertLessEqual(len(text.split()), 25, text)


class Tiles(unittest.TestCase):
    def data(self, **jobs_args) -> dict:
        j = jobs(**jobs_args)
        claims, rate = weekly(0, 0.1)
        shift = pd.Timestamp("2026-11-07") - claims.index[-1]
        claims.index, rate.index = claims.index + shift, rate.index + shift
        c = credit(0, 0, 0)
        def longer(s, step=0.0):
            """The same series with three more years before it (the page looks back two years)."""
            early = pd.date_range(end=s.index[0] - pd.DateOffset(months=1), periods=36, freq="MS")
            return pd.concat([pd.Series(s.iloc[0] - step * np.arange(36, 0, -1), index=early), s])
        move = lambda s: pd.Series(s.values, index=pd.date_range(end="2026-07-01", periods=len(s), freq="QS"))
        return {"claims": claims, "claims_rate": rate, "continuing_claims": pd.Series(-0.05, index=claims.index),
                "payrolls": longer(j["PAYEMS"], jobs_args.get("monthly_change", 150.0)), "hires": longer(j["JTSHIR"]),
                "median_weeks": longer(j["UEMPMED"]), "long_share": longer(j["LNS13025703"]),
                **{k: longer(s) for k, s in gauges().items()}, **{k: move(s) for k, s in c.items()}}

    def tiles(self, estimated=False, **jobs_args):
        d, today = self.data(**jobs_args), pd.Timestamp("2026-11-20")
        return summary.tiles(d, summary.statuses(d, today), today, estimated)

    def test_five_tiles(self):
        t = self.tiles()
        self.assertEqual([x["name"] for x in t], ["Job losses", "Hiring", "Time out of work", "Recession risk", "Consumer credit"])
        self.assertEqual([x["status"]["word"] for x in t], ["Low", "Solid", "Steady", "Quiet", "Steady"])
        self.assertEqual([x["figure"] for x in t], ["200,000", "+150,000", "10.0 weeks", "0 of 4", "2.0%"])
        self.assertTrue(all(x["icon"] and x["asof"] and "<svg" in x["spark"] for x in t))
        self.assertIn("months old", t[4]["asof"])                       # quarterly credit figures say how old they are

    def test_hiring_figure_matches_its_reason(self):
        self.assertEqual(self.tiles(monthly_change=40.0)[1]["figure"], "+40,000")
        self.assertEqual(self.tiles(monthly_change=-20.0)[1]["figure"], "−20,000")
        by_rate = self.tiles(hires=3.3)[1]                                # payrolls fine, slow because of the hires rate alone
        self.assertEqual((by_rate["status"]["word"], by_rate["figure"]), ("Slow", "3.3%"))
        self.assertEqual(by_rate["link"][0], "hiring.html")

    def test_estimated_week_is_labelled(self):
        self.assertTrue(self.tiles(estimated=True)[0]["asof"].endswith(", estimated"))

    def test_changes(self):
        d, today = self.data(), pd.Timestamp("2026-11-20")
        now, before = summary.statuses(d, today), summary.statuses(d, today)
        lines = summary.what_changed(d, now, before, UR)
        self.assertEqual(lines, ["No status changed.", "Unemployment was unchanged at 4.1% in October; payrolls rose 150,000.",
                                 "New claims: 200,000 a week, the same as four weeks ago."])
        before["hiring"] = {"word": "Slow", "colour": "amber"}
        self.assertEqual(summary.what_changed(d, now, before, UR)[0], "Hiring moved from Slow to Solid.")


class Watch(unittest.TestCase):
    def test_all_green(self):
        w = overview.warning_levels(live(), claims_table(), UR)
        self.assertEqual(w["closing"], "")
        self.assertLessEqual(len(w["items"]), 3)
        self.assertIn("Temporary-help jobs", w["items"][0]["bold"])          # the input pushing risk up comes first

    def test_new_claims_amber(self):
        w = overview.warning_levels(live(v_ic=0.17), claims_table(ic4_last=234_000), UR)
        measures = [i["bold"] for i in w["items"] if i["meter"] is not None]
        self.assertTrue(measures[0].startswith("New claims, 4-week average"), measures)

    def test_continuing_claims_red(self):
        w = overview.warning_levels(live(v_cc=0.25), claims_table(cc4_now=2_000_000, cc4_year_ago=1_600_000), UR)
        self.assertIn("past its warning level", w["closing"])

    def test_no_model_output(self):
        self.assertIsNone(overview.warning_levels(None, claims_table(), UR))


class Survey(unittest.TestCase):
    def test_weak_hiring(self):
        for change, hires, word in ((40, 3.8, "Slow"), (150, 3.3, "Slow"), (-20, 3.8, "Shrinking"), (150, 3.8, "Solid")):
            j = jobs(change, hires)
            self.assertEqual(rules.hiring_status(j["PAYEMS"], j["JTSHIR"])["word"], word)

    def test_survey_overrides_falling_claims(self):
        """Claims below a year ago, survey longer: the overall status is never 'Falling'."""
        j = jobs(median_rise=1.0, long_rise=2.0)
        c = rules.duration_status("green", rules.survey_status(j["UEMPMED"], j["LNS13025703"], "2026-11-12"))
        self.assertEqual((c["word"], c["colour"]), ("Lengthening", "amber"))

    def test_survey_rules(self):
        word = lambda m, g, today="2026-11-12": (rules.survey_status(
            jobs(median_rise=m, long_rise=g)["UEMPMED"], jobs(median_rise=m, long_rise=g)["LNS13025703"], today) or {}).get("word")
        self.assertEqual([word(1.5, 3), word(1.5, 2.9), word(0.75, 0.1), word(0.7, 1.4), word(2, -1), word(-1, -1)],
                         ["Lengthening fast", "Lengthening", "Lengthening", "Steady", "Steady", "Shortening"])
        self.assertIsNone(word(2, 4, "2027-03-01"))                       # too old to use
        self.assertEqual(rules.duration_status("green", None)["word"], "Claims steady")

    def test_month_not_collected(self):
        """October 2025 was never collected: the year-ago average uses the other two months, not three older ones."""
        s = pd.Series(np.arange(25.0), index=MONTHS).drop(pd.Timestamp("2025-10-01"))
        self.assertEqual(rules.year_change(s), round(23 - (10 + 11) / 2, 2))

    def test_duration_words(self):
        words = [overview.duration_watch(v)["word"] for v in (-0.01, 0.0, 0.099, 0.10, 0.199, 0.20)]
        self.assertEqual(words, ["Falling", "Steady", "Steady", "Rising", "Rising", "Rising fast"])


class WhatChanged(unittest.TestCase):
    def series(self, last_ic_jump, jobs_=None):
        rng = np.random.default_rng(2)
        ic = pd.Series(200_000 + rng.normal(0, 8_000, len(WEEKS)).round(-3), index=WEEKS)
        ic.iloc[-1] = ic.iloc[-2] + last_ic_jump
        ic4 = ic.rolling(4).mean().bfill()
        cc = pd.Series(1_700_000 + rng.normal(0, 20_000, len(WEEKS)).round(-3), index=WEEKS)
        cc.iloc[-1] = cc.iloc[-2] + 5_000
        return {"ICSA": ic, "IC4WSA": ic4, "CCSA": cc, "UNRATE": UR, **(jobs_ or JOBS)}

    def run_week(self, jump):
        claims = claims_table()
        return overview.what_changed(claims, datetime(2026, 11, 12, tzinfo=timezone.utc), live(), prev={},
                                     series=self.series(jump), ur_news=False)

    def test_large_move(self):
        out = self.run_week(30_000)
        self.assertTrue(out[0].endswith("(a larger move than usual)."), out[0])
        self.assertTrue(out[0].startswith("SA initial claims rose 30,000"), out[0])
        self.assertLessEqual(len(out), 4)

    def test_jobs_report(self):
        falling = jobs()
        falling["PAYEMS"].iloc[-1] = falling["PAYEMS"].iloc[-2] - 500
        s = self.series(1_000, falling)
        run = lambda news: overview.what_changed(claims_table(), datetime(2026, 11, 12, tzinfo=timezone.utc), live(),
                                                 prev={}, series=s, ur_news=news)
        out = run(True)
        self.assertEqual(out[0], "Hiring moved to Shrinking (from Solid).")
        self.assertEqual(out[-1], "October jobs report: unemployment 4.1%, unchanged; payrolls fell 500,000.")
        self.assertEqual(run(False)[-1], "No new jobs report this week. Latest (October): payrolls fell 500,000.")

    def test_ordinary_week(self):
        out = self.run_week(1_000)
        self.assertEqual(out[0], "Nothing unusual this week.")
        self.assertEqual(out[1], "The early-warning score is 2%, green, unchanged.")
        self.assertTrue(out[2].startswith("Weekly claims moved within their normal range: new claims"), out[2])
        self.assertLessEqual(len(out), 4)


if __name__ == "__main__":
    unittest.main()
