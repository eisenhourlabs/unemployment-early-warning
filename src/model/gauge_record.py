"""
Past record of each of the four recession gauges on the Recession & Fed page (redesign stage 6). It adds nothing to the
status rule: it splits the replay already made by summary_replay.py by gauge, and dates each gauge's first warning around
every recession.

Method: today's figures (only the Sahm indicator is as first published), each counted from the month it came out
(status_rules.RELEASE_LAG). False alarm = a month at the warning level with no recession then or within 12 months; months
whose outcome is not known yet are not judged. First warning = the first month at the warning level from 18 months before
the recession's first month to 3 months after its last (figures for those months are still coming out).
Writes data/model/gauge_record.csv (one row a gauge) and prints it. Run after summary_replay.py:
    .venv/bin/python src/model/gauge_record.py     (a few seconds; no key, no downloads)
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src" / "site"), str(ROOT / "src" / "model")]
from status_rules import GAUGES, RELEASE_LAG  # noqa: E402
from summary_replay import MODEL, read  # noqa: E402

SOURCE = {"yield_curve": ("NYFED_RECPROB", "value"), "bond_market": ("FED_EBP", "recession_prob_pct"),
          "current_data": ("RECPROUSM156N", "value"), "sahm": ("SAHMREALTIME", "value")}
LOOK_BACK = 18          # months before a recession in which a first warning is searched for
PUBLISHED_AFTER = 3     # and after its last month: figures for the recession are still coming out (2020 lasted two months)


def warnings(key: str) -> pd.Series:
    """True for each month in which the gauge's newest published figure was at its warning level."""
    level, months, _ = GAUGES[key]
    s = read(*SOURCE[key])
    on = (s > level if key == "current_data" else s >= level).rolling(months).sum() == months
    known = on.copy()
    known.index = (on.index + pd.Timedelta(days=RELEASE_LAG[key])).to_period("M")
    known = known[~known.index.duplicated(keep="last")]
    return known.reindex(pd.period_range(known.index[0], known.index[-1], freq="M")).ffill().astype(bool)


def recessions() -> list[tuple[pd.Period, pd.Period]]:
    rec = read("USREC")
    rec.index = rec.index.to_period("M")
    first = rec.index[(rec == 1) & (rec.shift(1) == 0)]
    return [(a, next(m for m in rec.index if m >= a and rec.get(m + 1, 0) == 0)) for a in first]


def record() -> pd.DataFrame:
    replay = pd.read_csv(MODEL / "summary_replay.csv", dtype=str, keep_default_na=False)
    rows = []
    for key in SOURCE:
        on = replay[replay.risk_on.str.split().map(lambda names: key in names)]
        judged = on[on.rec_within_12.isin(["True", "False"])]
        w = warnings(key)
        leads = []
        for start, end in recessions():
            if w.index[0] > start - LOOK_BACK:
                continue            # the gauge does not cover the whole search window
            hit = next((m for m in pd.period_range(start - LOOK_BACK, end + PUBLISHED_AFTER, freq="M") if w.get(m, False)), None)
            leads.append(f"{start}:{'missed' if hit is None else (start - hit).n}")
        rows.append({"gauge": key, "months_on": len(judged), "false_alarms": int((judged.rec_within_12 == "False").sum()),
                     "months_before_start": " ".join(leads)})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    table = record()
    table.to_csv(MODEL / "gauge_record.csv", index=False)
    print(table.to_string(index=False))
