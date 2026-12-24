"""
Quarterly figures for FP&A (redesign stage 5): the one place the quarterly rules live. The table on the Data page, the
file data/quarterly/quarterly.csv / .xlsx and the QoQ / YoY view of the charts all use it.

The rules are in docs/quarterly_rules.md; the setting for each measure is a row of config/quarterly_measures.csv:
  basis   average (of months, weeks or days) / end (last value in the quarter) / sum / published (quarterly source)
  change  pct (percent) or diff (points, weeks, thousands ...)
  qoq     "yes", or the reason why no QoQ is shown
In short: two finished quarters are compared in full. If either one is unfinished or has a missing month, only the
months (weeks, days) present in BOTH are compared. Nothing is filled in and nothing is annualised.

Run:  python src/site/quarterly.py --record     (refresh workflow) stores the first complete figure of each quarter in
                                                data/quarterly/first_published.csv; a stored figure is never changed
      python src/site/quarterly.py --draft DIR  writes the CSV and Excel file to DIR, to look at
"""

import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd

from common import (DOL, PROCESSED, ROOT, claims_weekly, dol_note, fred, is_estimate, is_preliminary)

CONFIG = ROOT / "config" / "quarterly_measures.csv"
FIRST = ROOT / "data" / "quarterly" / "first_published.csv"
COLUMNS = ["measure_id", "measure", "quarter", "quarter_start", "value", "unit", "basis", "status", "periods",
           "periods_present", "periods_expected", "qoq_change", "qoq_compares", "yoy_change", "yoy_compares",
           "change_unit", "data_through", "preliminary_periods", "estimated_periods", "first_published", "note"]
PERIOD_WORD = {"M": "months", "W": "weeks", "D": "days", "Q": "quarter"}


# ===========================================================================
# Reading
# ===========================================================================
def measures() -> pd.DataFrame:
    return pd.read_csv(CONFIG, dtype=str, keep_default_na=False)


def read_series(m, claims: pd.DataFrame) -> pd.Series:
    """The measure's published figures, indexed by date, blanks dropped (estimated claims weeks included)."""
    if m.table == "claims":
        s = claims.set_index("week_ended")[m.column]
    elif m.table == "flows":
        s = pd.read_csv(PROCESSED / "labor_flows_monthly.csv", parse_dates=["month"]).set_index("month")[m.column]
    elif m.table in ("exhaustion", "ar218"):
        name, date = {"exhaustion": ("exhaustion_duration_monthly.csv", "month_ended"),
                      "ar218": ("benefit_duration_quarterly.csv", "quarter_ended")}[m.table]
        d = pd.read_csv(DOL / name, parse_dates=[date])
        s = d[d.state == "US"].set_index(date)[m.column]
    elif m.table == "diff":
        s = fred(m.series_id).asfreq("MS").diff()          # a missing month leaves two blanks, never a double change
    elif m.column == "value":
        s = fred(m.series_id)
    else:
        s = pd.read_csv(PROCESSED / f"{m.series_id}.csv", parse_dates=["date"]).set_index("date")[m.column]
    return s.dropna().sort_index() * float(m.scale)


def week_sources(m, claims: pd.DataFrame) -> pd.Series | None:
    """Where each claims week comes from (official, preliminary, estimate), for the claims measures."""
    if m.series_id in ("ICSA", "ICNSA") or m.column == "ic_rate_sa":
        return claims.set_index("week_ended")["source_initial"]
    if m.series_id in ("CCSA", "CCNSA", "IURSA", "IURNSA") or m.column == "cc_rate_sa":
        return claims.set_index("week_ended")["source_continued"]
    return None


# ===========================================================================
# The rules
# ===========================================================================
def positions(index: pd.DatetimeIndex, freq: str) -> list[int]:
    """Where each date sits in its quarter: month 0-2, week 0-13, day 0-91. The same position in another quarter is
    'the same part of the quarter'."""
    start = index.to_period("Q").start_time
    if freq == "M":
        return list((index.month - 1) % 3)
    if freq == "Q":
        return [0] * len(index)
    days = (index.normalize() - start).days
    return list(days // 7) if freq == "W" else list(days)


@lru_cache(maxsize=None)
def expected(q: pd.Period, freq: str, weekday: int) -> int | None:
    """How many figures a full quarter has. Days: not stated (holidays differ by series)."""
    if freq == "W":
        return sum(d.weekday() == weekday for d in pd.date_range(q.start_time, q.end_time.normalize()))
    return {"M": 3, "Q": 1, "D": None}[freq]


def status_of(x: pd.Series, q: pd.Period, freq: str, last: pd.Timestamp, weekday: int) -> str:
    """complete / partial (its last figure is not out yet) / gap (over, but a figure is missing).
    x: the quarter's figures by position; last: the newest date of the whole series."""
    end = q.end_time.normalize()
    if freq == "D":
        over = last >= pd.offsets.BDay().rollback(end)
        missing = len(x) == 0 or x.index.min() > 6              # the series starts part-way through the quarter
    elif freq == "W":
        over = last > end - pd.Timedelta(days=7)
        missing = len(x) < expected(q, freq, weekday)
    else:
        over = last.to_period("Q") > q or freq == "Q" or (last.to_period("M") == end.to_period("M"))
        missing = len(x) < expected(q, freq, weekday)
    return "partial" if not over else "gap" if missing else "complete"


def summarise(x: pd.Series, basis: str) -> float:
    return {"average": x.mean, "sum": x.sum, "end": lambda: x.iloc[-1], "published": lambda: x.iloc[-1]}[basis]()


def period_names(q: pd.Period, pos: list[int], freq: str) -> str:
    """'Oct-Nov' for months 0 and 1 of a fourth quarter; 'weeks 1-11'; 'days to Dec 23'."""
    if not pos:
        return ""
    if freq == "M":
        month = lambda p: (q.start_time + pd.DateOffset(months=p)).strftime("%b")
        joined = pos[-1] - pos[0] == len(pos) - 1
        return month(pos[0]) if len(pos) == 1 else (f"{month(pos[0])}-{month(pos[-1])}" if joined
                                                     else " and ".join(month(p) for p in pos))
    if freq == "W":
        return f"weeks {pos[0] + 1}-{pos[-1] + 1}" if len(pos) > 1 else f"week {pos[0] + 1}"
    return f"days to {(q.start_time + pd.Timedelta(days=pos[-1])).strftime('%b')} {(q.start_time + pd.Timedelta(days=pos[-1])).day}"


def compare(now, then, q, b, basis, change, freq):
    """(change, what is compared) between quarter q and an earlier quarter b. now / then: (figures, status)."""
    (x, sx), (y, sy) = now, then
    if not len(x) or not len(y):
        return None, "no figure to compare with"
    if basis == "end":
        # quarter-end measures: the latest value against the earlier quarter's last value
        text = "quarter ends" if sx != "partial" else "latest with quarter end"
        if freq == "M" and sy == "gap" and y.index[-1] != 2:
            return None, "no figure to compare with"
    elif sx == sy == "complete":
        text = "full quarters"
    else:
        if freq == "D":
            if sy == "gap" or sx == "gap":
                return None, "no figure to compare with"
            y = y[y.index <= x.index[-1]]
        else:
            both = x.index.intersection(y.index)
            x, y = x[both], y[both]
        if not len(x) or not len(y):
            return None, "no months in common"
        text = f"{period_names(q, list(x.index), freq)} with {period_names(b, list(y.index), freq)}"
    new, old = summarise(x, basis), summarise(y, basis)
    if change == "pct":
        return ((new / old - 1) * 100 if old > 0 else None), text
    return new - old, text


def quarterly(s: pd.Series, freq: str, basis: str, change: str, qoq: str = "yes",
              sources: pd.Series | None = None) -> pd.DataFrame:
    """One row per quarter, from the series' first quarter to its latest, unrounded."""
    s = s.dropna().sort_index()
    q_of, last, weekday = s.index.to_period("Q"), s.index[-1], s.index[-1].weekday()
    pos = pd.Series(positions(s.index, freq), index=s.index)
    parts = {}
    by_quarter = dict(list(s.groupby(q_of)))
    for q in pd.period_range(q_of[0], q_of[-1], freq="Q"):
        mine = by_quarter.get(q, s.iloc[:0])
        x = pd.Series(mine.values, index=pos[mine.index].values, dtype=float)
        parts[q] = (x, status_of(x, q, freq, last, weekday), mine.index)
    rows = []
    for q, (x, status, days) in parts.items():
        row = {"quarter": q, "value": summarise(x, basis) if len(x) else None, "status": status,
               "periods": "", "periods_present": len(x), "periods_expected": expected(q, freq, weekday),
               "data_through": days[-1] if len(x) else None}
        if len(x):
            row["periods"] = (f"Q{q.quarter} {q.year}" if freq == "Q" else
                              f"{period_names(q, list(x.index), freq)} {'' if freq == 'M' else 'of '}"
                              f"{q.year if freq == 'M' else f'Q{q.quarter} {q.year}'}")
        for key, back in (("qoq", 1), ("yoy", 4)):
            if key == "qoq" and qoq != "yes":
                row["qoq_change"], row["qoq_compares"] = None, f"not shown: {qoq}"
                continue
            then = parts.get(q - back)
            row[f"{key}_change"], row[f"{key}_compares"] = (
                compare((x, status), then[:2], q, q - back, basis, change, freq) if then
                else (None, "no figure to compare with"))
        flags = sources.reindex(days) if sources is not None else pd.Series(dtype=object)
        row["estimated_periods"] = int(sum(is_estimate(v) for v in flags))
        row["preliminary_periods"] = int(sum(is_preliminary(v) and not is_estimate(v) for v in flags))
        missing = [p for p in range(3) if p not in x.index] if freq == "M" and status == "gap" else []
        started = q == q_of[0]
        row["note"] = ("The series starts in this quarter." if missing and started or status == "gap" and started else
                       "No figure for " + ", ".join(f"{period_names(q, [p], 'M')} {q.year}" for p in missing) + "."
                       if missing else "")
        if freq == "M" and status == "partial" and len(x) and x.index[-1] + 1 > len(x):
            row["note"] = "A month of this quarter was not published."
        rows.append(row)
    return pd.DataFrame(rows)


# ===========================================================================
# All measures together
# ===========================================================================
def build_table() -> pd.DataFrame:
    """Every measure and quarter, in the file's columns (values rounded to 4 decimals)."""
    claims, out = claims_weekly(), []
    first = pd.read_csv(FIRST, dtype={"quarter": str}) if FIRST.exists() else pd.DataFrame(
        columns=["measure_id", "quarter", "first_published", "data_through"])
    for m in measures().itertuples(index=False):
        t = quarterly(read_series(m, claims), m.frequency, m.basis, m.change, m.qoq, week_sources(m, claims))
        t["measure_id"], t["measure"], t["unit"], t["change_unit"] = m.measure_id, m.measure, m.unit, m.change_unit
        t["basis"] = {"average": f"average of {PERIOD_WORD[m.frequency]}", "sum": "sum of months", "end": "last value in the quarter",
                      "published": "as published"}[m.basis]
        stale = dol_note(m.series_id, m.measure) if m.table in ("exhaustion", "ar218") else None
        if stale:
            t.loc[t.index[-1], "note"] = " ".join(filter(None, [t.note.iloc[-1], stale]))
        t["quarter_start"] = [q.start_time for q in t.quarter]
        t["quarter"] = [str(q) for q in t.quarter]
        out.append(t)
    d = pd.concat(out, ignore_index=True)
    for c in ("value", "qoq_change", "yoy_change"):
        d[c] = pd.to_numeric(d[c]).round(4) + 0.0            # + 0.0 turns -0.0 into 0.0
    d["periods_expected"] = d.periods_expected.astype("Int64")
    d = d.merge(first[["measure_id", "quarter", "first_published"]], on=["measure_id", "quarter"], how="left")
    return d[COLUMNS]


def record_first(d: pd.DataFrame) -> pd.DataFrame:
    """Add the newest finished quarter of each measure to first_published.csv. Rows already there are never changed.
    A quarter with weeks estimated from state filings waits for the published figures."""
    old = pd.read_csv(FIRST, dtype=str) if FIRST.exists() else pd.DataFrame(
        columns=["measure_id", "quarter", "first_published", "data_through"], dtype=str)
    done = d[(d.status != "partial") & d.value.notna() & (d.estimated_periods == 0)].groupby("measure_id", sort=False).tail(1)
    have = set(zip(old.measure_id, old.quarter))
    new = pd.DataFrame([{"measure_id": r.measure_id, "quarter": r.quarter, "first_published": f"{r.value:.4f}",
                         "data_through": f"{r.data_through:%Y-%m-%d}"}
                        for r in done.itertuples() if (r.measure_id, r.quarter) not in have])
    all_rows = pd.concat([old, new], ignore_index=True)
    FIRST.parent.mkdir(parents=True, exist_ok=True)
    all_rows.to_csv(FIRST, index=False, lineterminator="\n")
    return new


# ===========================================================================
# The file
# ===========================================================================
COLUMN_HELP = [
    ["measure_id", "Fixed short name of the measure. Use this, not the name, in formulas and models"],
    ["measure", "Name in plain words"], ["quarter", "Calendar quarter, for example 2026Q3"],
    ["quarter_start", "First day of the quarter"], ["value", "The quarter's figure, rounded to 4 decimals (see basis)"],
    ["unit", "Unit of value"], ["basis", "How value is made: average of months, weeks or days; last value; sum; as published"],
    ["status", "complete; partial = quarter to date, more figures are still to come; gap = the quarter is over but a figure was never published, or the series starts part-way through it"],
    ["periods", "The months, weeks or days included. Weeks count from the first week that ends in the quarter"],
    ["periods_present", "How many figures are included"], ["periods_expected", "How many a full quarter has (blank for daily series)"],
    ["qoq_change", "QoQ, quarter over quarter: change from the quarter before. Never annualised"],
    ["qoq_compares", "What the QoQ change compares. If a quarter is not complete, only the same part of both quarters is compared, so the change can differ from the difference between the two values"],
    ["yoy_change", "YoY, year over year: change from the same quarter a year earlier"], ["yoy_compares", "What the YoY change compares"],
    ["change_unit", "Unit of both changes"], ["data_through", "Date of the latest figure included, as its publisher dates it (monthly series: usually the first of the month)"],
    ["preliminary_periods", "Claims weeks that are preliminary"], ["estimated_periods", "Claims weeks estimated from state filings while the Labor Department's release is delayed"],
    ["first_published", "The figure when this quarter first became complete in this file. Compare it with value to see revisions. Blank = not recorded (recording starts with the newest complete quarter on 2026-12-23)"],
    ["note", "Missing months and sources that have stopped updating"]]


def sheets(d: pd.DataFrame) -> list[tuple]:
    ms = measures()
    cat = pd.read_csv(ROOT / "config" / "series_catalog.csv", dtype=str, keep_default_na=False).set_index("series_id")
    info = [["measure_id", "measure", "unit", "basis", "change_unit", "QoQ shown", "source series", "source", "link", "credit", "note"]]
    basis = d.drop_duplicates("measure_id").set_index("measure_id").basis
    pages = {"NYFED_HHDC": "https://www.newyorkfed.org/microeconomics/hhdc", "NYFED_RECPROB": "https://www.newyorkfed.org/research/capital_markets/ycfaq",
             "FED_EBP": "https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html"}
    for m in ms.itertuples(index=False):
        ours = m.series_id == "labor_flows_monthly"
        source = "BLS and DOL, our calculation" if ours else cat.loc[m.series_id].source
        link = pages.get(m.series_id) or ("https://oui.doleta.gov/unemploy/DataDownloads.asp" if m.series_id.startswith("DOL_") else
                "https://fred.stlouisfed.org/" + ("" if ours else f"series/{m.series_id}"))
        credit = m.credit or (f"{source}; retrieved from FRED, Federal Reserve Bank of St. Louis" if "stlouisfed" in link else
                              f"{source}, Employment and Training Administration" if m.series_id.startswith("DOL_") else source)
        info.append([m.measure_id, m.measure, m.unit, basis[m.measure_id], m.change_unit, "yes" if m.qoq == "yes" else f"no: {m.qoq}",
                     m.series_id, source, link, credit, m.note])
    wide = d.pivot(index="quarter", columns="measure_id", values="value")[list(ms.measure_id)].sort_index(ascending=False)
    status = d[d.status == "partial"].groupby("measure_id").quarter.last()
    by_quarter = [["quarter"] + list(ms.measure), [""] + list(ms.unit),
                  ["quarter to date (not complete)"] + [status.get(i, "none") for i in ms.measure_id]]
    by_quarter += [[q] + [None if pd.isna(v) else float(v) for v in r] for q, r in zip(wide.index, wide.values)]
    r = d[d.first_published.notna() & ((d.value - d.first_published).abs() > 0.00005)]
    revised = [["measure_id", "measure", "quarter", "first_published", "value now", "difference"]]
    revised += [[x.measure_id, x.measure, x.quarter, x.first_published, x.value, round(x.value - x.first_published, 4)] for x in r.itertuples()]
    if len(revised) == 1:
        revised.append(["No quarter has changed since it was first recorded here."])
    about = [["Unemployment Watch: quarterly figures", ""], ["Quarters", "Calendar quarters"],
             ["Latest date in file", d.data_through.max().strftime("%Y-%m-%d")],
             ["Annualised?", "No. Official GDP headlines annualise the QoQ change; this file does not"],
             ["Quarter to date", "Marked partial. Compared only with the same months, weeks or days of the earlier quarter"],
             ["Revisions", "Publishers revise past figures. See first_published and the Revisions sheet"],
             ["Weeks", "A claims week belongs to the quarter in which it ends (Saturday)"],
             ["Columns", "Columns are not renamed, removed or reordered. New ones are added at the end"],
             ["Permanent link (CSV)", "https://unemployment-watch.pages.dev/data/quarterly/quarterly.csv"],
             ["Credit", "Each measure's source and credit are on the Measures sheet"],
             ["Note", "Published figures only, no forecasts. Public data. Not endorsed by any of the publishers"]]
    return [("Data", d), ("By quarter", by_quarter), ("Measures", info), ("Columns", [["column", "meaning"]] + COLUMN_HELP),
            ("Revisions", revised), ("About", about)]


def write_files(folder: Path, d: pd.DataFrame) -> None:
    from downloads import write_xlsx
    folder.mkdir(parents=True, exist_ok=True)
    d.to_csv(folder / "quarterly.csv", index=False, lineterminator="\n", date_format="%Y-%m-%d")
    write_xlsx(folder / "quarterly.xlsx", sheets(d))


if __name__ == "__main__":
    table = build_table()
    if "--record" in sys.argv:
        added = record_first(table)
        print(f"First complete figures recorded: {len(added)} new")
    if "--draft" in sys.argv:
        write_files(Path(sys.argv[sys.argv.index("--draft") + 1]), table)
        print(f"{len(table):,} rows, {table.measure_id.nunique()} measures")
