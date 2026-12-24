"""
NY Fed yield-curve recession probability: the chance of a US recession 12 months ahead, from the gap between
10-year and 3-month Treasury yields. One Excel file (old .xls format, read with the xlrd package), updated monthly.

The file lists each probability beside the month it is FOR. We date it by the month of the yields behind it, 12 months
earlier, which is when it was known, and keep the month it is for in target_month.
Terms (newyorkfed.org/privacy/termsofuse): copying and automated access allowed, with attribution.
"""

import pandas as pd

from other_common import download, monthly_release

SERIES_ID = "NYFED_RECPROB"
TITLE = "Probability of a US recession 12 months ahead, from the yield curve (New York Fed)"
UNITS = "Percent"
PAGE = "https://www.newyorkfed.org/research/capital_markets/ycfaq"
URL = "https://www.newyorkfed.org/medialibrary/media/research/capital_markets/allmonth.xls"


def read_rows(content: bytes) -> list[list]:
    """The first sheet as rows, with the Date column as real dates."""
    import xlrd      # here, not at the top, so the tests run without the package
    book = xlrd.open_workbook(file_contents=content)
    sheet = book.sheet_by_index(0)
    rows = [sheet.row_values(0)]
    for i in range(1, sheet.nrows):
        row = sheet.row_values(i)
        if isinstance(row[0], float):
            rows.append([xlrd.xldate_as_datetime(row[0], book.datemode)] + row[1:])
    return rows


def parse(rows: list[list]) -> pd.DataFrame:
    table = pd.DataFrame(rows[1:], columns=[str(c).strip() for c in rows[0]])
    prob = pd.to_numeric(table["Rec_prob"], errors="coerce")
    target = pd.to_datetime(table["Date"]).dt.to_period("M")
    out = pd.DataFrame({"date": (target - 12).dt.strftime("%Y-%m-01"), "value": (100 * prob).round(4),
                        "target_month": target.dt.strftime("%Y-%m-01")}).dropna(subset=["value"])
    if out.empty or not out.value.between(0, 100).all():
        raise ValueError("the probabilities are missing or outside 0-100%")
    return out.sort_values("date").reset_index(drop=True)


def fetch():
    df = parse(read_rows(download(URL)))
    # The NY Fed states no fixed day; the yields are complete at month end, so look from the 2nd business day.
    return df, monthly_release(pd.Timestamp(df.date.iloc[-1]), 2)
