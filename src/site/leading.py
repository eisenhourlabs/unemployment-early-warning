"""
The table of leading indicators, shown on the Recession & Fed page (a page of its own until redesign stage 6; its nine
charts are now built by hiring.py, recession.py and economy.py).
Review WP6: each indicator in the form that carries information (year-ago or 6-month changes, page_series), the table
sorted by how unusual each reading is on the risky side, and a "Lead in our tests" column.
Phase 3: the table shows the Layer 1 colours of the two panel triggers measured here (yield curve, NFCI); temp help
and the regional factory surveys are labeled as context (not counted in the overall status).
"""

import csv
from datetime import timedelta

import pandas as pd

from common import PROCESSED, ROOT, fmt_date, fmt_month, fred, fred_metadata, signal, value_on_or_before

# Layer 1 links (Phase 3): catalog series -> (trigger id, note). Panel triggers get their colour; context rows a label.
SIGNAL_FOR = {"T10Y3M": ("yield_curve", "long lead, often 12+ months; the trigger uses monthly averages"),
              "NFCI": ("nfci", "real-time history only since 2011")}
CONTEXT = {"TEMPHELPS": "temp_help", "GACDFSA066MSFRBPHI": "mfg", "GACDISA066MSFRBNY": "mfg"}


def signal_cell(sid: str, live: dict | None) -> dict | None:
    """What the Signal column shows for a series: a trigger colour, a context label, or nothing."""
    if live is None:
        return None
    if sid in SIGNAL_FOR:
        tid, note = SIGNAL_FOR[sid]
        row = next(r for r in live["triggers"]["rows"] if r["id"] == tid)
        return {"signal": signal(row["colour"]), "note": note}
    if sid in CONTEXT:
        out = {"context": "Shown for context"}
        c = next((c for c in live["score"]["contributions"] if c["input"] == CONTEXT[sid]), None)
        if sid == "TEMPHELPS" and c and c.get("sentence"):
            # Same words as the score's drivers on the Methods page, so the two pages never seem to disagree (3e-1 review)
            effect = "pushes the score up" if c["contribution"] > 0 else "pulls the score down"
            out["detail"] = f"{c['sentence']}; in the early-warning score this {effect}."
        return out
    if sid in DERIVED:
        return {"context": "Context: not part of the early-warning score"}
    return None


# Derived series (not from FRED) that also get a summary-table row: catalog ID -> how to read it.
# The state claims diffusion index lives on the States page; here it is context only, with no colour (Phase 4 4b).
def state_diffusion() -> pd.Series:
    d = pd.read_csv(PROCESSED / "states" / "diffusion_weekly.csv", parse_dates=["week_ended"])
    return d.set_index("week_ended").diffusion_ce_weighted_pct.dropna().round(1)


DERIVED = {"STATE_DIFFUSION": state_diffusion}

# Series shown as a % change vs. a year ago instead of their level (the level trends, or as a level it carried
# no warning in our screen; review WP6: permits as a level AUC 0.38 / 0.28, as a year-ago change 0.73 / 0.74).
YEAR_AGO_CHANGE = {"TEMPHELPS", "PERMIT", "JTSJOL", "LNS12032194"}
# Series shown as the change over 6 months, in percentage points (quits rate: as a level AUC 0.39 / 0.31, as a
# 6-month change 0.72 / 0.74; review WP6).
SIX_MONTH_CHANGE = {"JTSQUR"}
# Consumer sentiment is kept for reference (Troy, review WP6): its row is always last and is not ranked.
REFERENCE_ONLY = {"UMCSENT"}

# Where each row's chart is: a card on the Recession & Fed page, or the full address of a card on another page
# (rows without a chart have no link).
CHART_FOR = {"T10Y3M": "yield-curve", "NFCI": "financial-conditions", "NFCICREDIT": "financial-conditions",
             "DRTSCILM": "bank-standards",
             "TEMPHELPS": "hiring.html#card-temp-help", "AWHMAN": "hiring.html#card-factory-hours",
             "LNS12032194": "hiring.html#card-part-time-economic", "JTSQUR": "hiring.html#card-hiring-flows",
             "PERMIT": "economy.html#card-permits", "GACDFSA066MSFRBPHI": "economy.html#card-regional-surveys",
             "GACDISA066MSFRBNY": "economy.html#card-regional-surveys", "UMCSENT": "economy.html#card-sentiment",
             "STATE_DIFFUSION": "states.html#card-diffusion"}


def page_series(s: pd.Series, series_id: str) -> pd.Series:
    """The series as the page shows it: % change vs. a year ago for YEAR_AGO_CHANGE, the change over 6 months
    (percentage points) for SIX_MONTH_CHANGE, else as published."""
    if series_id in YEAR_AGO_CHANGE:
        monthly = s.asfreq("MS")
        return (100 * (monthly / monthly.shift(12) - 1)).dropna()
    if series_id in SIX_MONTH_CHANGE:
        monthly = s.asfreq("MS")
        return (monthly - monthly.shift(6)).dropna()
    return s


# Plain-English units for the summary table; any other series falls back to FRED's own units label.
UNITS = {"JTSQUR": "Change over 6 months, percentage points", "AWHMAN": "Hours",
         "DRTSCILM": "Net % of banks tightening",
         "T10Y3M": "Percentage points", "PERMIT": "Thousands of units, annual rate",
         "GACDFSA066MSFRBPHI": "Diffusion index", "GACDISA066MSFRBNY": "Diffusion index",
         "UMCSENT": "Index, 1966 Q1 = 100", "NFCICREDIT": "Index, 0 = average", "NFCI": "Index, 0 = average",
         "STATE_DIFFUSION": "Percent of covered jobs"}


def decimals_for(s: pd.Series, series_id: str) -> int:
    """Decimals the publisher uses (from the last 2 years of values), at most 2: 2.1 -> 1, 0.67 -> 2, 1398 -> 0.
    Calculated changes get 1."""
    if series_id in YEAR_AGO_CHANGE or series_id in SIX_MONTH_CHANGE:
        return 1
    recent = s.tail(500 if len(s) > 2000 else 24)
    for d in (0, 1):
        if ((recent * 10 ** d).round() - recent * 10 ** d).abs().max() < 1e-6:
            return d
    return 2


PERCENTILE_START = 1990   # one start year for every percentile in the table; later starts are flagged


# "Reading vs. history" labels (review WP6, Part B): risk_pct at or above each bound gets the label.
RISK_LABELS = [(80, "High"), (60, "Above normal"), (40, "Normal"), (0, "Low")]
YIELD_LOOKBACK = 18   # months; the yield curve is ranked on its lowest monthly average of the past 18 months


def risk_pct(history: pd.Series, latest: float) -> float:
    """Share (in %) of the history at or below the latest value, where both are already turned so that a higher
    value is riskier. 100 = the riskiest reading in the history; near 0 = the safest."""
    history = history.dropna()
    return 100.0 * float((history <= latest).mean())


def risk_label(pct: float) -> str:
    """'High' (80+), 'Above normal' (60 to under 80), 'Normal' (40 to under 60), 'Low' (under 40)."""
    return next(label for bound, label in RISK_LABELS if pct >= bound)


def ranking_series(s: pd.Series, sid: str, frequency: str) -> pd.Series:
    """The values the reading is ranked against. Weekly and daily series use month-start-labelled monthly values
    (the last reading of each month, so the cell can say "of months"), with the latest reading as the last value.
    The yield curve uses the lowest monthly-average spread of the past 18 months, the form the score uses
    (src/model/features.py), so its row does not drop the moment the curve turns back up."""
    if sid == "T10Y3M":
        monthly_avg = s.resample("MS").mean().dropna()
        return monthly_avg.rolling(YIELD_LOOKBACK).min().dropna()
    if frequency in ("weekly", "daily"):
        monthly = s.resample("MS").last().dropna()
        monthly.iloc[-1] = s.iloc[-1]
        return monthly
    return s


def summary_table(live: dict | None = None) -> list[dict]:
    """One row per active catalog series with leading_table = yes (add a catalog row to add a table row).

    Sorted by how unusual the latest reading is on the risky side (review WP6): risk_pct = share of values since
    PERCENTILE_START that are at or below the latest, after turning the series so that higher = riskier (catalog
    column risk_direction: 'down' = falling is toward risk). Rows without a risk_direction follow; consumer
    sentiment is always last and not ranked. The 3-month change is shown for information only."""
    meta = fred_metadata()
    with open(ROOT / "config" / "series_catalog.csv", newline="") as f:
        rows = [r for r in csv.DictReader(f)
                if r["status"] == "active" and r["leading_table"] == "yes"]
    table = []
    for r in rows:
        sid = r["series_id"]
        s = DERIVED[sid]() if sid in DERIVED else page_series(fred(sid), sid)
        freq = r["frequency"]
        monthly, quarterly = freq == "monthly", freq == "quarterly"
        latest_date, latest = s.index[-1], s.iloc[-1]
        # Change: vs. 3 months earlier (monthly), about 91 days earlier (daily / weekly) or the prior quarter
        if quarterly:
            before = s.iloc[-2]
        else:
            back = latest_date - (pd.DateOffset(months=3) if monthly else timedelta(days=91))
            _, before = value_on_or_before(s, back)
        dec = decimals_for(s, sid)
        change = round(latest - before, dec)
        if sid in YEAR_AGO_CHANGE:
            units = "% change vs. a year ago"
        else:
            units = UNITS[sid] if sid in UNITS else meta.loc[sid, "units"]
        risky_way = r.get("risk_direction", "")

        # Reading vs. history (Part B): where the latest value sits among all values since 1990
        ranked = ranking_series(s, sid, freq)
        hist = ranked[ranked.index.year >= PERCENTILE_START]
        late_start = hist.index[0] > pd.Timestamp(f"{PERCENTILE_START}-01-31")
        start = fmt_month(hist.index[0]) if late_start else PERCENTILE_START
        word = "quarters" if quarterly else "months"
        pct = None
        if sid in REFERENCE_ONLY:
            reading, group = "Shown for reference: not ranked", 2
        elif risky_way in ("up", "down"):
            sign = 1 if risky_way == "up" else -1
            pct = risk_pct(sign * hist, sign * hist.iloc[-1])
            reading, group = f"Riskier than {pct:.0f}% of {word} since {start} · {risk_label(pct)}", 0
        else:
            reading, group = "—", 1

        if quarterly:
            as_of = f"{fmt_month(latest_date)} survey"
        else:
            as_of = fmt_month(latest_date) if monthly else fmt_date(latest_date)
        change_text = "unchanged" if change == 0 else f"{'+' if change > 0 else '−'}{abs(change):,.{dec}f}"
        table.append({
            "name": r["name"],
            "id": sid,
            "units": units,
            "link": CHART_FOR.get(sid, ""),
            "latest": f"{latest:,.{dec}f}".replace("-", "−"),
            "as_of": as_of,
            "change": change_text + (" vs. prior quarter" if quarterly else ""),
            "arrow": "→" if change == 0 else ("↑" if change > 0 else "↓"),
            "direction": "flat" if change == 0 else ("up" if change > 0 else "down"),
            "reading": reading,
            "risk_pct": pct,
            "late_start": late_start and pct is not None,
            "lead": "none found" if sid in REFERENCE_ONLY else (r.get("tested_lead") or "not tested"),
            "sort": (group, -(pct or 0)),
            "yield_curve": sid == "T10Y3M",
            "signal": signal_cell(sid, live),
        })
    return sorted(table, key=lambda row: row["sort"])
