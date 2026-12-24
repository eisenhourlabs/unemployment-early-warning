"""
New serious delinquency on credit cards and auto loans: New York Fed, Household Debt and Credit Report.
The figure is the share of balances that became 90 or more days late, as published in the report's data file (one Excel
file per quarter, with the quarter in its name). Dated by the first day of the quarter, as FRED does.

Terms (newyorkfed.org/privacy/termsofuse): copying and automated access allowed, with the credit
"New York Fed Consumer Credit Panel / Equifax".
"""

import io
import re
from datetime import date, timedelta

import pandas as pd
import requests
from openpyxl import load_workbook

from other_common import NotYetPublished, download, stored

SERIES_ID = "NYFED_HHDC"
TITLE = "Balances newly 90+ days late: credit cards and auto loans (New York Fed Consumer Credit Panel / Equifax)"
UNITS = "Percent of balance"
PAGE = "https://www.newyorkfed.org/microeconomics/hhdc"
URL = "https://www.newyorkfed.org/medialibrary/interactives/householdcredit/data/xls/hhd_c_report_{q}.xlsx"
FIRST_QUARTER = pd.Period("2026Q3")     # asked for when we have no file yet
RELEASE_LAG = timedelta(days=40)        # 2026 reports came out Feb 10, Aug 11 and Nov 10, about 41 days after the quarter


def parse(sheets: list[list[tuple]]) -> pd.DataFrame:
    """The table is found by its title, because the report's page numbers can change."""
    rows = next((s for s in sheets if any("New Seriously Delinquent" in str(c) for r in s[:3] for c in r)), None)
    if rows is None:
        raise ValueError("no 'New Seriously Delinquent' table in the file")
    at = next(i for i, r in enumerate(rows) if "CC" in r and "AUTO" in r)
    card, auto = rows[at].index("CC"), rows[at].index("AUTO")
    out = []
    for r in rows[at + 1:]:
        label = next((m for c in r if (m := re.fullmatch(r"(\d\d):Q([1-4])", str(c).strip()))), None)
        if label:
            out.append({"date": f"20{label[1]}-{3 * int(label[2]) - 2:02d}-01", "card_pct": round(float(r[card]), 2),
                        "auto_pct": round(float(r[auto]), 2)})
    if not out:
        raise ValueError("no quarters in the 'New Seriously Delinquent' table")
    return pd.DataFrame(out).sort_values("date").reset_index(drop=True)


def release_after(quarter: pd.Period) -> date:
    """When the quarter after this one is expected."""
    return (quarter + 1).end_time.date() + RELEASE_LAG


def fetch():
    old = stored(SERIES_ID)
    quarter = FIRST_QUARTER if old is None else pd.Period(old.date.iloc[-1], "Q") + 1
    try:
        content = download(URL.format(q=f"{quarter.year}q{quarter.quarter}"))
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            raise NotYetPublished(f"the {quarter} report is not out yet") from None
        raise
    book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    df = parse([list(s.iter_rows(values_only=True)) for s in book.worksheets])
    return df, release_after(pd.Period(df.date.iloc[-1], "Q"))
