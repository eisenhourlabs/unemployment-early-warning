"""
Replay of the Summary page's three new statuses (Job losses, Recession risk, Consumer credit; redesign stage 4) over
2001-2026. The rules (src/site/status_rules.py) and the way they are judged were approved and committed in
docs/decisions.md (2026-12-23, commit a330efb) before this was first run.

Each row is the status on the last day of a month, from today's figures cut back by their release lag. Only the Sahm
indicator is as published at the time, so the result is flattered.
One rule was changed after the first run (Troy, decisions.md same date): one recession gauge alone has no colour. The
results as first judged, with that month amber, are in decisions.md and in the git history of the two files below.
Writes data/model/summary_replay.csv (one row a month) and summary_replay_summary.csv (one row a status and period).
Run: .venv/bin/python src/model/summary_replay.py     (a few seconds; no key, no downloads)
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "site"))
from common import claims_weekly  # noqa: E402
from status_rules import credit_status, job_loss_status, recession_status  # noqa: E402

MODEL = ROOT / "data" / "model"
PERIODS = {"2001-03": ("2001-01", "2003-12"), "2007-10": ("2007-01", "2010-12"), "2020-21": ("2020-01", "2021-12"),
           "2022-25": ("2022-01", "2025-12"), "All months 2001-2026": ("2001-01", "2026-12")}
FIRST_MONTHS = {"2001": "2001-04", "2008": "2008-01", "2020": "2020-03"}      # NBER, first month of each recession
WARN = ("amber", "red")


def read(sid: str, col: str = "value") -> pd.Series:
    return pd.read_csv(ROOT / "data" / "processed" / f"{sid}.csv", parse_dates=["date"]).set_index("date")[col].dropna()


def replay() -> pd.DataFrame:
    claims4 = read("IC4WSA")
    rate4 = claims_weekly().set_index("week_ended")["ic_rate_sa_4wk_per10k"].dropna()
    gauges = {"yield_curve": (read("NYFED_RECPROB"), 45), "current_data": (read("RECPROUSM156N"), 65),
              "sahm": (read("SAHMREALTIME"), 40), "bond_market": (read("FED_EBP", "recession_prob_pct"), 38)}
    cards = read("DRCCLACBS")
    credit = {"bank_cards": (cards, 150), "new_late_cards": (read("NYFED_HHDC", "card_pct"), 132),
              "new_late_autos": (read("NYFED_HHDC", "auto_pct"), 132)}
    rec = read("USREC")
    ur = read("UNRATE").asfreq("MS").rolling(3, min_periods=2).mean()
    rows = []
    for month in pd.date_range("2001-01-01", "2026-11-01", freq="MS"):
        day = month + pd.offsets.MonthEnd(0)
        known = lambda s, lag: s[s.index + pd.Timedelta(days=lag) <= day]
        jobs = job_loss_status(known(claims4, 5), known(rate4, 5), day)
        risk = recession_status({k: known(*v) for k, v in gauges.items()}, day)
        cr = credit_status({k: known(*v) for k, v in credit.items()}, day, min_usable=1)

        # What happened next, on today's figures (None = not known yet)
        at = lambda s, k: s.get(month + pd.DateOffset(months=k))
        future = [at(ur, k) for k in range(1, 13)]
        ur_up = any(v is not None and pd.notna(v) and v - ur[month] >= 0.5 - 1e-9 for v in future) if pd.notna(ur[month]) else None
        if ur_up is False and future[-1] is None:
            ur_up = None
        in_rec = rec[month] == 1
        ahead = lambda n: [at(rec, k) for k in range(0, n + 1)]
        rec_within = lambda n: True if 1 in ahead(n) else (None if ahead(n)[-1] is None else False)
        quarter = month.to_period("Q").start_time
        q = lambda k: cards.get(quarter + pd.DateOffset(months=3 * k))
        later = lambda k: None if q(0) is None or q(k) is None else q(k) / q(0) - 1
        higher_2q = None if later(2) is None else later(2) > 0
        up10_4q = None if later(4) is None else later(4) >= 0.10
        rows.append({"month": f"{month:%Y-%m}", "in_recession": in_rec,
                     "jobs": jobs["word"], "jobs_colour": jobs["colour"], "jobs_rise": round(jobs["rise"], 3),
                     "jobs_level": round(jobs["level"], 3), "jobs_trouble": True if in_rec and ur_up is None else ur_up,
                     "risk": risk["word"], "risk_colour": risk["colour"], "risk_on": " ".join(risk["on"]),
                     "risk_old": " ".join(risk["old"]), "rec_within_12": rec_within(12), "rec_within_6": rec_within(6),
                     "credit": cr["word"], "credit_colour": cr["colour"], "credit_measures": len(cr["change"]),
                     "credit_higher_2q": higher_2q, "credit_up10_4q": up10_4q})
    return pd.DataFrame(rows)


def judge(r: pd.DataFrame, name: str) -> dict:
    """Counts for one status in one period, by the approved definitions."""
    warn = r[f"{name}_colour"].isin(WARN)
    green = r[f"{name}_colour"] == "green"
    if name == "jobs":      # right = unemployment rises within 12 months, or a recession is on
        ok = r.jobs_trouble.where(r.jobs_trouble.notna() & ~r.in_recession, r.jobs_trouble.where(~r.in_recession, True))
        bad_green = r.jobs_trouble
    elif name == "risk":
        ok, bad_green = r.rec_within_12, r.rec_within_6
    else:
        warn &= r.credit.str.startswith("Worsening")
        ok, bad_green = r.credit_higher_2q, r.credit_up10_4q
    warn_known, green_known = warn & ok.notna(), green & bad_green.notna()
    return {"status": name, "months": len(r), "green": int(green.sum()),
            "amber": int((r[f"{name}_colour"] == "amber").sum()), "red": int((r[f"{name}_colour"] == "red").sum()),
            "warnings_judged": int(warn_known.sum()), "false_alarms": int((warn_known & (ok == False)).sum()),  # noqa: E712
            "green_judged": int(green_known.sum()), "green_wrong": int((green_known & (bad_green == True)).sum())}  # noqa: E712


def lateness(r: pd.DataFrame) -> list[str]:
    """Status at each start, and how many months before (-) or after (+) it the status first warned."""
    out = []
    by = r.set_index("month")

    def line(name, label, start):
        c = by[f"{name}_colour"]
        i = list(by.index).index(start)
        if c.iloc[i] in WARN:
            k = i
            while k > 0 and c.iloc[k - 1] in WARN:
                k -= 1
            return f"{name:<7}{label}: {by[name].iloc[i]}, warning since {by.index[k]} ({k - i:+d} months)"
        nxt = next((k for k in range(i, len(c)) if c.iloc[k] in WARN), None)
        return f"{name:<7}{label}: LATE ({by[name].iloc[i]}), first warning {by.index[nxt] if nxt else 'never'}" + (f" ({nxt - i:+d} months)" if nxt else "")
    for name in ("jobs", "risk"):
        out += [line(name, f"recession of {y}, from {m}", m) for y, m in FIRST_MONTHS.items()]
    cards = read("DRCCLACBS")
    up = cards / cards.shift(4) - 1 >= 0.10
    for d in up.index[up & ~up.shift(1, fill_value=False)]:
        end = f"{(d + pd.DateOffset(months=2)):%Y-%m}"
        if end in by.index:
            out.append(line("credit", f"card delinquency up 10%+ from {d.to_period('Q')}, end {end}", end))
    return out


if __name__ == "__main__":
    table = replay()
    table.to_csv(MODEL / "summary_replay.csv", index=False)
    s = pd.DataFrame([{"period": p, **judge(table[(table.month >= a) & (table.month <= b)], n)}
                      for n in ("jobs", "risk", "credit") for p, (a, b) in PERIODS.items()])
    s.to_csv(MODEL / "summary_replay_summary.csv", index=False)
    print(s.to_string(index=False))
    print("\n".join(lateness(table)))
