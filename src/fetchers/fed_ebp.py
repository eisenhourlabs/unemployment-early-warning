"""
Excess bond premium (Federal Reserve Board staff): the part of corporate bond spreads that expected defaults do not
explain, a measure of investors' appetite for risk, and the 12-month recession probability the staff derive from it.
One CSV at a permanent address, updated on the fourth business day of each month. The whole history can be revised.

Public domain; cite Favara, Gilchrist, Lewis and Zakrajsek (2016), "Updating the Recession Risk and the Excess Bond
Premium", FEDS Notes. The Board calls it a staff research product, not an official statistical release.
"""

import io

import pandas as pd

from other_common import download, monthly_release

SERIES_ID = "FED_EBP"
TITLE = "Excess bond premium, and the 12-month recession probability based on it (Federal Reserve Board staff)"
UNITS = "Percentage points (value); percent (recession_prob_pct)"
PAGE = ("https://www.federalreserve.gov/econres/notes/feds-notes/"
        "updating-the-recession-risk-and-the-excess-bond-premium-20161006.html")
URL = "https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv"


def parse(content: bytes) -> pd.DataFrame:
    raw = pd.read_csv(io.BytesIO(content))
    out = pd.DataFrame({"date": pd.to_datetime(raw["date"]).dt.strftime("%Y-%m-01"), "value": raw["ebp"].round(4),
                        "recession_prob_pct": (100 * raw["est_prob"]).round(4)}).dropna(subset=["value"])
    if out.empty or not out.recession_prob_pct.dropna().between(0, 100).all():
        raise ValueError("the probabilities are missing or outside 0-100%")
    return out.sort_values("date").reset_index(drop=True)


def fetch():
    df = parse(download(URL))
    return df, monthly_release(pd.Timestamp(df.date.iloc[-1]), 4)
