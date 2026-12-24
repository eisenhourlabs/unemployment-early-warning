"""
Share of US businesses using AI in the last two weeks: Census Bureau, Business Trends and Outlook Survey (BTOS).
One Excel file (National.xlsx), updated every two weeks.

Starts with the survey round of Nov 17-30, 2025. Census then changed the question from AI "in producing goods or
services" to AI "in any of its business functions", and the answer jumped from about 10% to 17%: earlier figures are
not comparable, so they are left out. In the December 2026 file the same question says "Super Intelligence or SI
(formerly referred to as Artificial Intelligence or AI)". If the wording changes again, the run prints a warning.
"""

import io
from datetime import timedelta

import pandas as pd
from openpyxl import load_workbook

from other_common import download, stored

SERIES_ID = "CENSUS_AI_USE"
TITLE = "Businesses that used AI in any business function in the last two weeks (Census Bureau, BTOS)"
UNITS = "Percent of businesses"
PAGE = "https://www.census.gov/hfp/btos/data_downloads"
URL = "https://www.census.gov/hfp/btos/downloads/National.xlsx"
FIRST_ROUND = "202524"
WORDING = ("In the last two weeks, did this business use Super Intelligence or SI (formerly referred to as Artificial "
           "Intelligence or AI) in any of its business functions?")


def parse(estimates: list[tuple], dates: list[tuple]) -> tuple[pd.DataFrame, list, str]:
    """(table, release dates of later rounds, the question's wording) from the two sheets' rows."""
    header = [str(c) for c in estimates[0]]
    found = [r for r in estimates[1:] if str(r[3]).strip() == "Yes"
             and str(r[1]).startswith("In the last two weeks, did this business use")
             and "any of its business functions" in str(r[1]) and "Intelligence" in str(r[1])]
    if len(found) != 1:
        raise ValueError(f"expected one AI-use question in the Census file, found {len(found)}")
    columns = [str(c) for c in dates[0]]
    code, end, published = (columns.index(c) for c in ("Smpdt", "Col End", "Publication Date"))
    rounds = {str(r[code]): (pd.Timestamp(r[end]), pd.Timestamp(r[published])) for r in dates[1:]
              if str(r[code]).isdigit() and r[end] and r[published]}
    rows = []
    for name, cell in zip(header, found[0]):
        if name.isdigit() and name >= FIRST_ROUND and str(cell).endswith("%"):
            rows.append({"date": rounds[name][0].strftime("%Y-%m-%d"), "value": float(str(cell).rstrip("%")),
                         "round": int(name)})
    if not rows:
        raise ValueError("no AI-use figures in the Census file")
    table = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    latest = str(table["round"].iloc[-1])
    return table, sorted(p for c, (_, p) in rounds.items() if c > latest), str(found[0][1])


def fetch():
    book = load_workbook(io.BytesIO(download(URL)), data_only=True)
    df, later, question = parse(list(book["Response Estimates"].iter_rows(values_only=True)),
                                list(book["Collection and Reference Dates"].iter_rows(values_only=True)))
    if not question.startswith(WORDING):
        print(f"::warning::{SERIES_ID}: Census changed the question; check that figures still compare: {question[:200]}")
    old = stored(SERIES_ID)
    if old is not None:      # keep rounds that Census drops from its file one day
        df = pd.concat([old[~old.date.isin(df.date)], df]).sort_values("date").reset_index(drop=True)
    expected = later[0].date() if later else pd.Timestamp(df.date.iloc[-1]).date() + timedelta(days=18)
    return df, expected
