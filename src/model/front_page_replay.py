"""
Replay of the front page status rules (src/site/status_rules.py) over 2001-2026 (redesign stage 2).
The rules and the way they are judged were written in docs/decisions.md (2026-12-23) before this was first run.

Each row is the status on the last day of a month:
  * payrolls: as published at the time (ALFRED); hires rate: the same from Aug 2010, earliest version before that;
  * survey durations, claims and the unemployment outcome: today's revised figures, cut back by their release lag.
Writes data/model/front_page_replay.csv (one row a month) and front_page_replay_summary.csv (one row a period).
Run: .venv/bin/python src/model/front_page_replay.py     (a few seconds; no key, no downloads)
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src" / "site"), str(ROOT / "src" / "model")]
from realtime import as_known_on  # noqa: E402
from status_rules import avg3, duration_status, hiring_status, survey_status  # noqa: E402

MODEL = ROOT / "data" / "model"
SURVEY_LAG = pd.Timedelta(days=40)       # same release as the unemployment rate (config/model_series.csv)
PERIODS = {"2001-03": ("2001-01", "2003-12"), "2007-10": ("2007-01", "2010-12"), "2020-21": ("2020-01", "2021-12"),
           "2022-25": ("2022-01", "2025-12"), "All months 2001-2026": ("2001-01", "2026-12")}


def processed(sid: str) -> pd.Series:
    return pd.read_csv(ROOT / "data" / "processed" / f"{sid}.csv", parse_dates=["date"]).set_index("date")["value"].dropna()


def replay() -> pd.DataFrame:
    median, share, ur, pay = (processed(s) for s in ("UEMPMED", "LNS13025703", "UNRATE", "PAYEMS"))
    trig = pd.read_csv(MODEL / "triggers_monthly.csv", parse_dates=["month"]).set_index("month")
    score = pd.read_csv(MODEL / "score_display_monthly.csv", parse_dates=["month"]).set_index("month").colour
    m3, g3, u3 = avg3(median), avg3(share), avg3(ur)
    rows = []
    for month in pd.date_range("2001-01-01", "2026-11-01", freq="MS"):
        day = month + pd.offsets.MonthEnd(0)
        known = lambda s: s[s.index + SURVEY_LAG <= day]
        survey = survey_status(known(median), known(share), day)
        p, h = as_known_on("PAYEMS", day), as_known_on("JTSHIR", day)
        hire = hiring_status(p, h)
        claims_low, cont = trig.claims_vs_low_color.get(month), trig.cont_claims_yoy_color.get(month)
        if cont not in ("green", "amber", "red"):
            continue
        dur = duration_status(cont, survey)
        if month not in score.index:         # the monthly score file ends before the last month
            continue
        old_clear = claims_low == "green" and cont == "green" and score[month] == "green"
        base = (m3.index[m3.index + SURVEY_LAG <= day])[-1]        # latest survey month known that day
        at = lambda s, k: s.get(base + pd.DateOffset(months=k), float("nan"))
        rev = pay[pay.index <= hire["month"]]
        share_up = at(g3, 12) - at(g3, 0)
        ur_up = max((at(u3, k) - at(u3, 0) for k in range(1, 13) if pd.notna(at(u3, k))), default=float("nan"))
        full_year = pd.notna(at(u3, 12))
        rows.append({
            "month": f"{month:%Y-%m}", "hiring": hire["word"], "hiring_colour": hire["colour"],
            "payroll_avg3": round(hire["avg3"], 1), "payroll_avg3_revised": round((rev.iloc[-1] - rev.iloc[-4]) / 3, 1),
            "hires_avg3": hire["hires_avg3"], "hires_real_time": h.attrs["real_time"],
            "duration": dur["word"], "duration_colour": dur["colour"], "claims_band": cont,
            "survey": survey["word"] if survey else "", "median_change": survey["median_change"] if survey else None,
            "long_change": survey["long_change"] if survey else None,
            "old_all_clear": old_clear,
            "new_all_clear": old_clear and dur["colour"] == "green" and hire["colour"] == "green",
            "share_up_next12": round(share_up, 2), "ur_up_next12": round(ur_up, 2),
            "higher_6m_later": (at(m3, 6) > at(m3, 0) or at(g3, 6) > at(g3, 0)) if pd.notna(at(m3, 6)) else None,
            "trouble_next12": bool(share_up >= 3 or ur_up >= 0.5) if full_year else None})
    return pd.DataFrame(rows)


def summary(r: pd.DataFrame) -> pd.DataFrame:
    out = []
    for name, (a, b) in PERIODS.items():
        d = r[(r.month >= a) & (r.month <= b)]
        shrinking, truly = d.hiring == "Shrinking", d.payroll_avg3_revised < 0
        longer = d.duration.isin(["Lengthening", "Lengthening fast"])
        rose = d.share_up_next12 >= 3
        known = d[d.trouble_next12.notna()]
        bad = known.trouble_next12.astype(bool)
        out.append({
            "period": name, "months": len(d),
            **{f"hiring_{w.lower()}": int((d.hiring == w).sum()) for w in ("Solid", "Slow", "Shrinking")},
            "shrinking_but_not_revised": int((shrinking & ~truly).sum()), "shrinking_missed": int((~shrinking & truly).sum()),
            **{f"duration_{c}": int((d.duration_colour == c).sum()) for c in ("green", "amber", "red")},
            "old_duration_green": int((d.claims_band == "green").sum()),
            "duration_late": int((rose & (d.duration_colour == "green")).sum()), "duration_late_of": int(rose.sum()),
            "old_duration_late": int((rose & (d.claims_band == "green")).sum()),
            "lengthening_false": int((longer & (d.higher_6m_later == False)).sum()),       # noqa: E712
            "lengthening_judged": int((longer & d.higher_6m_later.notna()).sum()),
            "old_all_clear": int(known.old_all_clear.sum()), "old_all_clear_wrong": int((known.old_all_clear & bad).sum()),
            "new_all_clear": int(known.new_all_clear.sum()), "new_all_clear_wrong": int((known.new_all_clear & bad).sum()),
            "calm_months": int((~bad).sum())})
    return pd.DataFrame(out)


if __name__ == "__main__":
    table = replay()
    table.to_csv(MODEL / "front_page_replay.csv", index=False)
    s = summary(table)
    s.to_csv(MODEL / "front_page_replay_summary.csv", index=False)
    print(s.set_index("period").T.to_string())
