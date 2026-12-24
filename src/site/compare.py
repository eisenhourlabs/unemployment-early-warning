"""
Compare tool on the Data page (redesign stage 5): today beside 2001, 2008 and 2020. Published history only.

The line-up rule was written before any date was calculated (docs/quarterly_rules.md, section D): month 0 is the month
unemployment was lowest in that expansion, by the same rule for all four, today included. Lining today up with the start
of a recession would suggest that one has begun.
"""

import json

import pandas as pd

from common import claims_weekly, fmt_month, fred, is_estimate

BEFORE, AFTER = 12, 48
PAST = {"2001": 2001, "2008": 2008, "2020": 2020}      # episode -> year its recession began (NBER months, USREC)
# id, button, unit of the change, change ("diff" or "pct"), decimals, which end of the line is the bad one
MEASURES = [("ur", "Unemployment rate", "points", "diff", 1, "max"),
            ("ic", "New claims rate", "%", "pct", 0, "max"),
            ("cc", "Continuing claims rate", "%", "pct", 0, "max"),
            ("jobs", "Payroll jobs", "%", "pct", 1, "min"),
            ("weeks", "Median weeks unemployed", "weeks", "diff", 1, "max")]


def smooth(s: pd.Series) -> pd.Series:
    """3-month average, with at least 2 of the 3 months present."""
    return s.asfreq("MS").rolling(3, min_periods=2).mean()


def by_month(weekly: pd.Series) -> pd.Series:
    """Monthly average of a weekly series; a month counts once its last week is in."""
    weekly = weekly.dropna()
    m = weekly.groupby(weekly.index.to_period("M")).mean()
    m.index = m.index.to_timestamp()
    if (weekly.index[-1] + pd.Timedelta(days=7)).month == weekly.index[-1].month:
        m = m.iloc[:-1]
    return m


def episodes(ur: pd.Series, usrec: pd.Series) -> dict[str, dict]:
    """{episode: {low: month 0, recession: first recession month or None}} by the line-up rule."""
    on = usrec[usrec == 1].index
    one = pd.DateOffset(months=1)
    starts = [d for d in on if usrec.get(d - one, 0) == 0]
    ends = [d for d in on if usrec.get(d + one, 0) == 0]
    avg, out = smooth(ur).round(6), {}

    def low(after, to):
        w = avg[(avg.index > after) & (avg.index <= to)].dropna()
        return w[w == w.min()].index[-1]                    # a tie takes the latest month

    for name, year in PAST.items():
        start = next(d for d in starts if d.year == year)
        out[name] = {"low": low(max(e for e in ends if e < start), start - one), "recession": start}
    out["Today"] = {"low": low(ends[-1], ur.last_valid_index()), "recession": None}
    return out


def gap(a: pd.Timestamp, b: pd.Timestamp) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def build(out) -> dict:
    """The tool's data and tables; writes data/compare/episodes.csv (every line, every measure)."""
    claims = claims_weekly()
    rates = claims.set_index("week_ended")
    ur = fred("UNRATE").asfreq("MS")
    data = {"ur": ur, "ic": by_month(rates.ic_rate_sa * 100), "cc": by_month(rates.cc_rate_sa),
            "jobs": fred("PAYEMS"), "weeks": fred("UEMPMED")}
    eps = episodes(ur, fred("USREC"))
    now = gap(eps["Today"]["low"], ur.last_valid_index())
    end = now + 6 if now > 42 else AFTER
    order = ["Today", *PAST]
    views, rows = [], []
    for mid, name, unit, kind, dec, worst in MEASURES:
        s, base = data[mid].asfreq("MS"), smooth(data[mid])
        lines, table = {}, []
        for e in order:
            zero = eps[e]["low"]
            line = []
            for k in range(-BEFORE, end + 1):
                when = zero + pd.DateOffset(months=k)
                v = s.get(when)
                change = None if v is None or pd.isna(v) else float(v - base[zero] if kind == "diff"
                                                                    else (v / base[zero] - 1) * 100)
                line.append(None if change is None else round(change, 3))
                if change is not None:
                    rows.append([name, unit, e, k, when.strftime("%Y-%m-%d"), round(float(v), 4), round(change, 3)])
            lines[e] = line
        latest = gap(eps["Today"]["low"], s.last_valid_index())       # each measure's own newest month
        form = lambda v: "\u2014" if v is None else (("+" if round(v, dec) > 0 else "\u2212" if round(v, dec) < 0 else "")
                                                     + f"{abs(v):.{dec}f}")
        for e in order:
            after = [v for v in lines[e][BEFORE:] if v is not None]
            table.append({"name": e if e == "Today" else f"{e} downturn", "low": fmt_month(eps[e]["low"]),
                          "recession": "\u2014" if e == "Today" else f"month {gap(eps[e]['low'], eps[e]['recession'])}",
                          "cells": [form(lines[e][BEFORE + k]) for k in (12, 24, latest)],
                          "worst": form(max(after) if worst == "max" else min(after))})
        views.append({"id": mid, "name": name, "unit": unit, "decimals": dec, "worst": worst, "lines": lines,
                      "latest": latest, "head": ["After 12 months", "After 24", f"After {latest} (now)",
                                                 "Highest" if worst == "max" else "Lowest"], "table": table})
    folder = out / "data" / "compare"
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["measure", "change_in", "episode", "months_since_low", "month", "value",
                                "change_since_low"]).to_csv(folder / "episodes.csv", index=False, lineterminator="\n")
    est = any(is_estimate(v) for v in claims.source_initial.tail(12)) or any(is_estimate(v) for v in claims.source_continued.tail(12))
    return {"views": views, "now": now, "low": fmt_month(eps["Today"]["low"]), "estimated": est,
            "months": [gap(eps[e]["low"], eps[e]["recession"]) for e in PAST],
            "json": json.dumps({"from": -BEFORE, "to": end, "recession": {e: gap(eps[e]["low"], eps[e]["recession"]) for e in PAST},
                                "views": [{k: v[k] for k in ("id", "name", "unit", "decimals", "worst", "lines")} for v in views]},
                               separators=(",", ":"), allow_nan=False)}
