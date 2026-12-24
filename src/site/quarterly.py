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
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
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


def status_of(x: dict, q: pd.Period, freq: str, last: pd.Timestamp, weekday: int) -> str:
    """complete / partial (its last figure is not out yet) / gap (over, but a figure is missing).
    x: the quarter's figures by position; last: the newest date of the whole series."""
    end = q.end_time.normalize()
    if freq == "D":
        over = last >= pd.offsets.BDay().rollback(end)
        missing = not x or min(x) > 6                           # the series starts part-way through the quarter
    elif freq == "W":
        over = last > end - pd.Timedelta(days=7)
        missing = len(x) < expected(q, freq, weekday)
    else:
        over = last.to_period("Q") > q or freq == "Q" or last.to_period("M") == end.to_period("M")
        missing = len(x) < expected(q, freq, weekday)
    return "partial" if not over else "gap" if missing else "complete"


def summarise(values: list[float], basis: str) -> float:
    if basis == "average":
        return sum(values) / len(values)
    return sum(values) if basis == "sum" else values[-1]


def period_names(q: pd.Period, pos: list[int], freq: str) -> str:
    """'Oct-Nov' for months 0 and 1 of a fourth quarter; 'weeks 1-11'; 'days to Dec 23'."""
    if not pos:
        return ""
    if freq == "M":
        name = lambda p: MONTHS[(q.quarter - 1) * 3 + p]
        joined = pos[-1] - pos[0] == len(pos) - 1
        return name(pos[0]) if len(pos) == 1 else (f"{name(pos[0])}-{name(pos[-1])}" if joined
                                                    else " and ".join(name(p) for p in pos))
    if freq == "W":
        return f"weeks {pos[0] + 1}-{pos[-1] + 1}" if len(pos) > 1 else f"week {pos[0] + 1}"
    day = q.start_time + pd.Timedelta(days=pos[-1])
    return f"days to {MONTHS[day.month - 1]} {day.day}"


def compare(now, then, q, b, basis, change, freq):
    """(change, what is compared) between quarter q and an earlier quarter b. now / then: (figures, status)."""
    (x, sx), (y, sy) = now, then
    nothing = (None, "no figure to compare with")
    if not x or not y:
        return nothing
    if basis == "end":
        text = "quarter ends"
        if sx == "partial" and b == q - 4:
            # quarter to date, YoY: the same month or date a year earlier (decision 2026-12-23, after real figures)
            here = max(x)
            y = {p: v for p, v in y.items() if (p == here if freq == "M" else p <= here)}
            text = (f"{period_names(q, [here], freq)} with {period_names(b, [here], freq)}" if freq == "M"
                    else "latest with same date a year earlier")
            if not y:
                return nothing
        else:
            if freq == "M" and sy == "gap" and max(y) != 2:
                return nothing
            if sx == "partial":
                text = "latest with quarter end"
    elif sx == sy == "complete":
        text = "full quarters"
    else:
        if freq == "D":
            if sy == "gap" or sx == "gap":
                return nothing
            y = {p: v for p, v in y.items() if p <= max(x)}
        else:
            both = [p for p in x if p in y]
            x, y = {p: x[p] for p in both}, {p: y[p] for p in both}
        if not x or not y:
            return None, "no months in common"
        text = f"{period_names(q, list(x), freq)} with {period_names(b, list(y), freq)}"
    new, old = summarise(list(x.values()), basis), summarise(list(y.values()), basis)
    if change == "pct":
        return ((new / old - 1) * 100 if old > 0 else None), text
    return new - old, text


def quarterly(s: pd.Series, freq: str, basis: str, change: str, qoq: str = "yes",
              sources: pd.Series | None = None) -> pd.DataFrame:
    """One row per quarter, from the series' first quarter to its latest, unrounded."""
    s = s.dropna().sort_index()
    q_of, last, weekday = s.index.to_period("Q"), s.index[-1], s.index[-1].weekday()
    figures, days = {}, {}                                     # quarter -> {position: figure}, and its dates
    for q, p, v, d in zip(q_of, positions(s.index, freq), s.tolist(), s.index):
        figures.setdefault(q, {})[int(p)] = v
        days.setdefault(q, []).append(d)
    parts = {q: (figures.get(q, {}), status_of(figures.get(q, {}), q, freq, last, weekday))
             for q in pd.period_range(q_of[0], q_of[-1], freq="Q")}
    label = sources.to_dict() if sources is not None else {}
    rows = []
    for q, (x, status) in parts.items():
        dates = days.get(q, [])
        row = {"quarter": q, "value": summarise(list(x.values()), basis) if x else None, "status": status,
               "periods": "", "periods_present": len(x), "periods_expected": expected(q, freq, weekday),
               "data_through": dates[-1] if dates else None}
        if x:
            row["periods"] = (f"Q{q.quarter} {q.year}" if freq == "Q" else f"{period_names(q, list(x), freq)} {q.year}"
                              if freq == "M" else f"{period_names(q, list(x), freq)} of Q{q.quarter} {q.year}")
        for key, back in (("qoq", 1), ("yoy", 4)):
            if key == "qoq" and qoq != "yes":
                row["qoq_change"], row["qoq_compares"] = None, f"not shown: {qoq}"
                continue
            then = parts.get(q - back)
            row[f"{key}_change"], row[f"{key}_compares"] = (
                compare((x, status), then, q, q - back, basis, change, freq) if then
                else (None, "no figure to compare with"))
        flags = [label.get(d) for d in dates]
        row["estimated_periods"] = sum(is_estimate(v) for v in flags)
        row["preliminary_periods"] = sum(is_preliminary(v) and not is_estimate(v) for v in flags)
        missing = [p for p in range(3) if p not in x] if freq == "M" and status == "gap" else []
        row["note"] = ("The series starts in this quarter." if status == "gap" and q == q_of[0] else
                       "No figure for " + ", ".join(f"{period_names(q, [p], 'M')} {q.year}" for p in missing) + "."
                       if missing else "")
        if freq == "M" and status == "partial" and x and max(x) + 1 > len(x):
            row["note"] = "A month of this quarter was not published."
        rows.append(row)
    return pd.DataFrame(rows)


# ===========================================================================
# All measures together
# ===========================================================================
def build_table(charts_too: bool = False) -> pd.DataFrame:
    """Every measure and quarter, in the file's columns (values rounded to 4 decimals).
    charts_too: also the measures that may be charted but not downloaded (in_file = no in the settings)."""
    claims, out = claims_weekly(), []
    first = pd.read_csv(FIRST, dtype={"quarter": str}) if FIRST.exists() else pd.DataFrame(
        columns=["measure_id", "quarter", "first_published", "data_through"])
    for m in measures().itertuples(index=False):
        if m.in_file != "yes" and not charts_too:
            continue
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


def offered(d: pd.DataFrame) -> pd.DataFrame:
    """Only the measures the file may hold (in_file = yes in the settings)."""
    ms = measures()
    return d[d.measure_id.isin(ms[ms.in_file == "yes"].measure_id)].reset_index(drop=True)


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
# The table on the page, and the QoQ / YoY view of the charts
# ===========================================================================
MINUS = "\u2212"
CHANGE_WORD = {"Percent": "%", "Percentage points": " pts", "Weeks": " wks", "Thousands a month": "k"}
VALUE_FORM = {"Percent": "{}%", "Thousands a month": "{}k", "Billions of 2017 dollars, annual rate": "${}bn"}


def number(v: float, decimals: int, sign: bool = False) -> str:
    text = f"{abs(v):,.{decimals}f}"
    nought = float(text.replace(",", "")) == 0
    return text if nought else (MINUS if v < 0 else "+" if sign else "") + text


def usual(text: str) -> bool:
    return text in ("full quarters", "quarter ends", "latest with quarter end", "latest with same date a year earlier")


def page_table(d: pd.DataFrame) -> dict:
    """The short table on the page: the quarter under way ("so far"), the last finished calendar quarter with its
    changes, and the two before it. Each cell says so when its quarter is not complete."""
    ms = measures()
    ms = ms[ms.page_order != ""].sort_values("page_order", key=lambda c: c.astype(int))
    now = pd.Period(d[d.measure_id.isin(ms.measure_id)].quarter.max(), "Q")
    head = [now - 3, now - 2, now - 1]
    at = d.set_index(["measure_id", "quarter"])
    groups, notes, marked, estimated = [], [], False, 0

    def value(r, m):
        if r is None or pd.isna(r.value):
            return {"text": "not published yet", "small": ""}
        dec = int(m.page_decimals)
        small = ""
        if r.status != "complete":
            small = (f"{r.periods_present} of {r.periods_expected} weeks" if m.frequency == "W" else
                     r.periods.rsplit(" ", 1)[0] if m.frequency == "M" else r.periods.split(" of ")[0].replace("days to", "to"))
            if r.estimated_periods:
                small += f", {r.estimated_periods} estimated"
        text = number(r.value, dec, sign=m.unit == "Thousands a month")
        return {"text": VALUE_FORM.get(m.unit, "{}").format(text), "small": small}

    def change(r, m, key):
        nonlocal marked
        v = None if r is None else getattr(r, f"{key}_change")
        if v is None or pd.isna(v):
            return {"text": "\u2014", "small": ""}
        text = getattr(r, f"{key}_compares")
        # A star where a missing month narrows the comparison: fewer months compared than the quarter's figure holds
        months = text.split(" with ")[0] if " with " in text else ""
        star = (not usual(text) and m.frequency == "M" and m.basis != "end"
                and (r.status == "complete" or months != r.periods.rsplit(" ", 1)[0]))
        marked = marked or star
        return {"text": number(v, int(m.page_decimals) if m.change != "pct" else 1, sign=True)
                + CHANGE_WORD.get(m.change_unit, "") + ("*" if star else ""), "small": text if star else ""}

    for m in ms.itertuples(index=False):
        row = lambda q: at.loc[(m.measure_id, str(q))] if (m.measure_id, str(q)) in at.index else None
        last, current = row(now - 1), row(now)
        estimated += sum(int(r.estimated_periods) for r in (last, current) if r is not None)
        cells = [value(row(q), m) for q in head] + [change(last, m, "qoq"), change(last, m, "yoy")]
        if not groups or groups[-1]["name"] != m.group:
            groups.append({"name": m.group if m.group != "Rates and recession gauges" else "Interest rates", "key": m.group, "rows": []})
        groups[-1]["rows"].append({"id": m.measure_id, "name": m.measure, "cells": cells,
                                   "sofar": None if current is None else
                                   [value(current, m), change(current, m, "qoq"), change(current, m, "yoy")]})
        for r in (last, current):
            if r is not None and "last updated" in str(r.note):
                notes.append(r.note)
    if estimated:
        notes.insert(0, f"{estimated} claims weeks are estimated from state filings, because the Labor Department's "
                        "weekly release is delayed. Official figures will replace them.")
    name = lambda q: f"Q{q.quarter} {q.year}"
    return {"head": [name(q) for q in head], "last": name(now - 1), "current": name(now), "current_id": str(now),
            "before": name(now - 1), "year_ago": name(now - 4), "groups": groups, "notes": notes, "marked": marked}


def add_to_charts(charts: list[dict], d: pd.DataFrame) -> int:
    """Give each chart named in the settings its quarterly figures, for the Level / QoQ / YoY control (site.js).
    Returns how many of these charts have it. The settings' chart column can name several charts, separated by ";"; a chart
    that lists its measures ("measures") gets them in its own drawing order."""
    ms, n = measures(), 0
    for c in charts:
        mine = ms[ms.chart.map(lambda names: c["id"] in names.split(";"))]
        if mine.empty:
            continue
        if c.get("measures"):
            mine = mine.set_index("measure_id", drop=False).loc[c["measures"]]
        series = []
        for m in mine.itertuples(index=False):
            t = d[d.measure_id == m.measure_id]
            rows = []
            for r in t.itertuples():
                q = pd.Period(r.quarter, "Q")
                pick = lambda v: None if pd.isna(v) else float(v)
                rows.append([r.quarter, (q.start_time + pd.Timedelta(days=45)).strftime("%Y-%m-%d"), pick(r.value),
                             pick(r.qoq_change), pick(r.yoy_change), r.status, r.periods,
                             "" if r.qoq_compares == "full quarters" else r.qoq_compares,
                             "" if r.yoy_compares == "full quarters" else r.yoy_compares])
            series.append({"id": m.measure_id, "name": m.measure, "unit": m.unit, "change_unit": m.change_unit,
                           "basis": t.basis.iloc[0], "rows": rows})
        c["quarterly"] = {"series": series, "no_qoq": "" if mine.qoq.iloc[0] == "yes" else mine.qoq.iloc[0],
                          "suffix": CHANGE_WORD.get(mine.change_unit.iloc[0], "")}
        n += 1
    return n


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
    ms = ms[ms.in_file == "yes"]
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
