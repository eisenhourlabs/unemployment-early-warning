"""
Economy & Credit page (economy.html, redesign stage 6): the Consumer credit tile's status and its three measures, then
charts on households and on the wider economy. Called by build_site.py.
"""

from datetime import datetime

import pandas as pd
import plotly.graph_objects as go

import leading
import summary
from ai_work import year_change
from common import (ACCENT, GREYS, add_recession_shading, add_zero_line, base_layout, by_id, card, dates, fred, line_chart, lines_chart, plain,
                    quarter_note)

INTRO = "Are households keeping up with their payments, and is the economy giving them the income to do it?"
QUARTER = "Q%q %Y"      # how a quarterly date reads in a tooltip
NYFED_TERMS = "Subject to the Terms of Use at newyorkfed.org."
MEANING = {
    "Worsening fast": "Most of the three late-payment measures are up by 20% or more in a year.",
    "Worsening": "Most of the three late-payment measures are up by 10% or more in a year.",
    "High": "Late payments are not rising much, but most of the three measures are in the top quarter of their history.",
    "Improving": "Most of the three late-payment measures are down by 10% or more in a year.",
    "Steady": "The three late-payment measures have not moved together by 10% or more in a year.",
    "No recent data": "Too few of the three late-payment measures are up to date."}


def status_card(built: datetime) -> dict:
    s = summary.today_statuses(built)[1]["credit"]
    text = MEANING[s["word"]]
    if s["word"] != "High" and s.get("high"):
        names = [summary.CREDIT_TEXT[k][0].lower() for k in s["high"]]
        text += " In the top quarter of its history: " + "; ".join(names) + "."
    return summary.status_card("Consumer credit", s, text)


def gdp_chart() -> dict:
    """Growth on the quarter before, at an annual rate, with the Atlanta Fed's estimate of the quarter not yet published.
    GDPNow is copyrighted: shown with its citation, never in the CSV, and the chart has no image button."""
    g = fred("GDPC1")
    growth = (((g / g.shift(1)) ** 4 - 1) * 100).dropna().round(2)
    now = fred("GDPNOW")
    name = lambda d: f"Q{d.quarter} {d.year}"
    fig = go.Figure(go.Bar(x=dates(growth.index), y=plain(growth.values), name="Real GDP growth", marker=dict(color=ACCENT),
                           meta={"role": "main"}, hovertemplate="%{y:+.1f}%<extra>Real GDP growth</extra>"))
    why = "The broadest measure of the economy."
    if now.index[-1] > growth.index[-1]:
        why += " The diamond is an estimate for the quarter not yet published."
        fig.add_trace(go.Scatter(
            x=dates(now.index[-1:]), y=plain(now.values[-1:]), mode="markers", name=f"Atlanta Fed GDPNow estimate, {name(now.index[-1])}: {now.iloc[-1]:.1f}%",
            marker=dict(symbol="diamond-open", size=13, color=GREYS[0], line=dict(width=3)), meta={"role": "grey0", "forecast": True},
            hovertemplate="%{y:+.1f}%<extra>GDPNow estimate</extra>"))
    add_zero_line(fig)
    add_recession_shading(fig, growth.index[0])
    base_layout(fig, "Percent, annual rate", QUARTER)
    c = card("gdp-growth", "Economic growth (real GDP)", why,
             "Source: BEA via FRED (GDPC1), change on the quarter before at an annual rate, seasonally adjusted, from 1947. Estimate: Federal "
             "Reserve Bank of Atlanta, GDPNow [GDPNOW], retrieved from FRED, Federal Reserve Bank of St. Louis; shown with this citation, "
             "not in the download. Grey bands: NBER recessions." + quarter_note(growth),
             fig, ["quarter_start", "real_gdp_growth_annual_rate_pct"], [[d, v] for d, v in zip(dates(growth.index), plain(growth.values))], zero=True)
    c["no_image"] = True
    return c


def build(built: datetime) -> dict:
    data = summary.today_statuses(built)[0]
    late = line_chart(
        "card-delinquency", "Card balances 30+ days late, at banks", "The longest record of card trouble here: it starts in 1991.",
        "Source: Federal Reserve Board via FRED (DRCCLACBS). Percent of credit card balances at commercial banks, seasonally adjusted, "
        "quarterly.", data["bank_cards"], "Late card balances", "Percent of balances", "%{y:.2f}%", "card_delinquency_rate_pct",
        freq="QS", x_hover=QUARTER, note=quarter_note)
    new = lines_chart(
        "new-late-balances", "Balances that became 90+ days late", "New trouble on cards and auto loans, from credit reports.",
        f"Source: New York Fed Consumer Credit Panel / Equifax. {NYFED_TERMS} Percent of balances, quarterly, from 2003.",
        [(data["new_late_cards"], "Credit cards", "Cards"), (data["new_late_autos"], "Auto loans", "Autos")],
        "Percent of balances", "%{y:.2f}%", ["quarter_start", "credit_cards_pct", "auto_loans_pct"], freq="QS", x_hover=QUARTER, note=quarter_note)
    new["measures"] = ["NYFED_CARDS", "NYFED_AUTOS"]
    standards = line_chart(
        "card-standards", "Banks tightening credit card standards", "Above zero, more banks are making cards harder to get than easier.",
        "Source: Federal Reserve Board, Senior Loan Officer Opinion Survey, via FRED (DRTSCLCC). Net percent of banks, quarterly, from 1996.",
        fred("DRTSCLCC"), "Net share tightening", "Net % of banks tightening", "%{y:.1f}", "net_pct_banks_tightening_card_loans",
        zero_line=True, freq="QS", x_hover="%b %Y survey")
    income = line_chart(
        "real-income", "Income after tax and inflation, vs. a year ago", "What households have to spend and to repay debt with.",
        "Source: BEA via FRED (DSPIC96). Percent change in real disposable personal income vs. 12 months earlier, monthly, from 1960.",
        year_change("DSPIC96"), "% change vs. a year ago", "% change vs. a year ago", "%{y:+.1f}%", "real_disposable_income_pct_change", zero_line=True)
    saving = line_chart(
        "saving-rate", "Saving rate", "A low rate leaves less cushion when a job is lost.",
        "Source: BEA via FRED (PSAVERT). Percent of after-tax income, seasonally adjusted, monthly, from 1959.",
        fred("PSAVERT"), "Saving rate", "Percent", "%{y:.1f}%", "saving_rate_pct")
    inflation = lines_chart(
        "inflation", "Inflation", "Prices rising faster than pay squeeze household budgets.",
        "Sources: BLS (CPIAUCSL) and BEA (PCEPILFE) via FRED. Percent change vs. 12 months earlier, monthly, from 1960. Gap: no October 2025 CPI.",
        [(year_change("CPIAUCSL"), "Consumer prices (CPI)", "CPI"), (year_change("PCEPILFE"), "Core PCE (no food or energy)", "Core PCE")],
        "% change vs. a year ago", "%{y:.1f}%", ["date", "cpi_pct_change", "core_pce_pct_change"], zero_line=True)
    wider = [gdp_chart(), inflation, *by_id(leading.build(built)["charts"], "permits", "regional-surveys", "sentiment")]
    households = [late, new, standards, income, saving]
    table = summary.credit_table(data)
    asof = sorted({r["asof"] for r in table})
    return {"intro": INTRO, "status": status_card(built), "credit": table,
            "credit_note": f"Figures for {' and '.join(asof)}. Federal Reserve Board; New York Fed Consumer Credit Panel / Equifax.",
            "charts": households + wider,
            "sections": [{"title": "Households and credit", "why": "Late payments come out six weeks to two months after the quarter ends.",
                          "charts": households},
                         {"title": "The wider economy", "why": "Growth, prices, and early signs from housing and factories.", "charts": wider}]}
