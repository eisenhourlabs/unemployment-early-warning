"""
Recession & Fed page (recession.html, redesign stage 6), in this order:
  1. the Summary tile's status, its four published gauges with what each measures and its past record, and their charts;
  2. what the Fed expects, interest rates, financial conditions and bank lending;
  3. our own forecast ranges and what-if paths (the model output that was on Outlook), and reference tables in closed boxes.
The gauge record comes from src/model/gauge_record.py. The Fed projections are reference markers, never a download.
Called by build_site.py.
"""

from datetime import datetime

import pandas as pd

import leading
import outlook
import summary
from common import MODEL, by_id, fmt_date, fred, line_chart, lines_chart

INTRO = "Is a recession coming, or already here? Four published gauges first, then what the Fed expects, then our own forecast ranges."
RECENT = ["2001-04", "2008-01", "2020-03"]      # first month of each recession since 2001 (NBER, as in the replay)
# Charts of the leading-indicators table that are on other pages
CHART_HOME = {"temp-help": "hiring.html", "factory-hours": "hiring.html", "part-time-economic": "hiring.html",
              "permits": "economy.html", "regional-surveys": "economy.html", "sentiment": "economy.html"}


def gauge_records() -> dict[str, str]:
    """One plain sentence or two on how each gauge has done, from data/model/gauge_record.csv."""
    out = {}
    for r in pd.read_csv(MODEL / "gauge_record.csv").itertuples(index=False):
        leads = {k: None if v == "missed" else int(v) for k, v in (x.rsplit(":", 1) for x in r.months_before_start.split())}
        false = f"Since 2001, {r.false_alarms} of its {r.months_on} warning months {'was a false alarm' if r.false_alarms == 1 else 'were false alarms'}."
        if r.gauge == "yield_curve" and None not in leads.values() and min(leads.values()) > 0:
            text = f"Reached its level {min(leads.values())} to {max(leads.values())} months before each of the {len(leads)} recessions since 1970."
        else:
            def when(start):
                n = leads[start]
                year = start[:4]
                if n is None:
                    return f"{year}: missed"
                return f"{year}: {'at the start' if n == 0 else f'{abs(n)} month' + ('s' if abs(n) > 1 else '') + (' before' if n > 0 else ' after') + ' the start'}"
            text = "; ".join(when(s) for s in RECENT) + "."
        out[r.gauge] = f"{text} {false}"
    return out


def status_card(built: datetime) -> dict:
    data, st = summary.today_statuses(built)
    s = st["risk"]
    records = gauge_records()
    rows = summary.gauge_table(data, s)
    for key, row in zip(summary.GAUGE_TEXT, rows):
        row["record"] = records[key]
    n_old = len(s["old"])
    title = f"Recession risk: {len(s['on'])} of {len(s['usable'])} gauges at a warning level"
    text = "A count of gauges, not a probability." + (f" {n_old} more {'is' if n_old == 1 else 'are'} out of date and not counted." if n_old else "")
    return {**summary.status_card(title, s, text), "gauges": rows}


def fed_table() -> dict | None:
    """The range in force and the middle projections of the Fed's policymakers (FRED UNRATEMD, FEDTARMD)."""
    upper, lower = fred("DFEDTARU").dropna(), fred("DFEDTARL").dropna()
    moves = upper[upper.diff().fillna(0) != 0]
    since, step = moves.index[-1], upper.diff()[moves.index[-1]]
    u, r = fred("UNRATEMD").dropna(), fred("FEDTARMD").dropna()
    years = sorted(set(u.index) & set(r.index))
    if not years:
        return None
    meta = pd.read_csv(summary.PROCESSED / "_metadata.csv").set_index("series_id")
    published = str(meta.loc["FEDTARMD", "last_updated"])[:10]
    return {"target": f"The Fed's target for its main interest rate is {lower.iloc[-1]:.2f}% to {upper.iloc[-1]:.2f}%, in effect since "
                      f"{fmt_date(since)}, when it {'rose' if step > 0 else 'fell'} by {abs(step):.2f} point.",
            "published": fmt_date(published), "years": [y.year for y in years],
            "rows": [("Unemployment rate, fourth quarter", [f"{u[y]:.1f}%" for y in years]),
                     ("Fed funds rate, year end", [f"{r[y]:.1f}%" for y in years])]}


def rates_chart() -> dict:
    """Upper limit of the target range, 2-year and 10-year Treasury yields; the CSV has the lower limit too."""
    business = lambda sid: fred(sid).dropna().asfreq("B").ffill(limit=3)
    c = lines_chart(
        "interest-rates", "Fed target and Treasury yields",
        "The Fed sets the shortest rate; markets set the others. Longer yields steer the cost of fixed-rate borrowing.",
        "Source: Federal Reserve Board via FRED (DFEDTARU, DFEDTARL, DGS2, DGS10). Percent, daily. The Fed has set a range since "
        "December 16, 2008; its upper limit is drawn, and both limits are in the CSV.",
        [(business("DFEDTARU"), "Fed target, upper limit", "Fed"), (business("DGS2"), "2-year Treasury", "2-year"),
         (business("DGS10"), "10-year Treasury", "10-year")],
        "Percent", "%{y:.2f}%", ["date", "fed_target_upper_pct", "treasury_2y_pct", "treasury_10y_pct"],
        freq="B", monthly=False, x_hover="%b %-d, %Y")
    lower = {f"{d:%Y-%m-%d}": v for d, v in business("DFEDTARL").items()}
    c["table"]["columns"].append("fed_target_lower_pct")
    for row in c["table"]["rows"]:
        row.append(lower.get(row[0]))
    c["measures"] = ["DFEDTARU", "DGS2", "DGS10"]
    return c


def build(built: datetime, ou: dict | None = None) -> dict:
    """ou: what outlook.build returned (the model output), if it is already there."""
    ou = ou or outlook.build(built)
    data = summary.today_statuses(built)[0]
    ahead = lines_chart(
        "recession-ahead", "Looking ahead: chance of a recession in the next year",
        "Two estimates from financial markets. Warning levels: 30% for the yield curve, 50% for corporate bonds.",
        "Sources: Federal Reserve Bank of New York (yield curve: chance that a recession is on 12 months later; dated by the month of the "
        "yields), subject to the Terms of Use at newyorkfed.org; Federal Reserve Board staff, FEDS Notes (excess bond premium: chance of a "
        "recession within 12 months), from 1973. Percent, monthly.",
        [(data["yield_curve"], "Yield curve (New York Fed)", "Yield curve"), (data["bond_market"], "Corporate bonds (Fed Board staff)", "Bonds")],
        "Percent", "%{y:.0f}%", ["date", "yield_curve_recession_probability_pct", "bond_market_recession_probability_pct"], zero_line=True)
    ahead["measures"] = ["NYFED_RECPROB", "FED_EBP_PROB"]
    now = line_chart(
        "recession-now", "Is one under way? Jobs, income, output and sales",
        "Warning level: above 80% for three months. It confirms a recession; it does not warn early.",
        "Source: Chauvet and Piger via FRED (RECPROUSM156N). Smoothed chance that a recession is on, percent, monthly, from June 1967; about "
        "two months behind and revised.",
        data["current_data"], "Chance a recession is on", "Percent", "%{y:.1f}%", "recession_probability_pct", zero_line=True)
    sahm = line_chart(
        "sahm", "Unemployment's rise from its low (Sahm rule)", "Warning level: 0.50 point. Usually reached in the first months of a recession.",
        "Source: Sahm rule, real-time version, via FRED (SAHMREALTIME). Three-month average of the unemployment rate above its low of the "
        "past year, percentage points, monthly, from 1959.",
        data["sahm"], "Sahm indicator", "Percentage points", "%{y:.2f}", "sahm_indicator_pp", zero_line=True)
    lead = leading.build(built)
    curve, conditions, banks = by_id(lead["charts"], "yield-curve", "financial-conditions", "bank-standards")
    gauges, fed = [ahead, now, sahm, curve], [rates_chart(), conditions, banks]
    forecast = [c for c in ou["charts"] if c["id"] == "unemployment-rate"]
    table = [{**r, "link": f"{CHART_HOME[r['link']]}#card-{r['link']}" if r["link"] in CHART_HOME else r["link"]} for r in lead["summary"]]
    model = {k: ou.get(k) for k in ("available", "note", "event", "tiles", "forecasts", "tail_horizons", "triggers", "watch")}
    return {**model, "intro": INTRO, "status": status_card(built), "fed": fed_table(), "indicators": table,
            "triggers_link": "#triggers", "score_link": "outlook.html#score", "charts": gauges + fed + forecast,
            "gauge_charts": gauges, "fed_charts": fed, "forecast_charts": forecast}
