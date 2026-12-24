"""
Shared helpers for the few sources that are not on FRED (redesign stage 3). One small fetcher per source:
    nyfed_recession.py        NY Fed yield-curve recession probability
    fed_ebp.py                Federal Reserve Board excess bond premium
    census_ai.py              Census Bureau: share of businesses using AI
    nyfed_household_debt.py   NY Fed Household Debt and Credit: new serious delinquency
other_sources.py runs all four.

Each fetcher has fetch(), which returns a table (first column "date") and the date its next figures are expected.
That date is kept in data/processed/_metadata_other.csv, and the source is not asked again before it.

Saved files: data/processed/<ID>.csv (latest figures) and, when something changed, a dated copy in
data/vintages/<ID>/ (these publishers keep no public record of their own revisions).
"""

import io
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
from pandas.tseries.holiday import USFederalHolidayCalendar
from pandas.tseries.offsets import CustomBusinessDay

sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh_plan  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PROCESSED = ROOT / "data" / "processed"
VINTAGES = ROOT / "data" / "vintages"
FETCH_LOG = ROOT / "data" / "fetch_log.csv"
METADATA = PROCESSED / "_metadata_other.csv"
HEADERS = {"User-Agent": "unemployment-early-warning"}   # plain and honest; never a browser's name
WAIT_AFTER_REFUSAL = timedelta(days=7)
WAIT_BETWEEN_REQUESTS = timedelta(hours=20)              # at most one try a day


class NotYetPublished(Exception):
    """The source answered normally, but the new figures are not out yet. Not a failure."""


def download(url: str) -> bytes:
    """One request, no retries: if it fails, the next refresh asks again."""
    r = requests.get(url, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.content


def business_day(year: int, month: int, n: int) -> date:
    """The n-th business day of a month (US federal holidays are not business days)."""
    day = CustomBusinessDay(calendar=USFederalHolidayCalendar())
    return pd.date_range(f"{year}-{month:02d}-01", periods=n, freq=day)[-1].date()


def monthly_release(latest: pd.Timestamp, n: int) -> date:
    """When the month after `latest` is expected: the n-th business day of the month after that."""
    due = latest + pd.DateOffset(months=2)
    return business_day(due.year, due.month, n)


def may_ask(series_id: str, now: datetime, log: pd.DataFrame, next_release: str) -> tuple[bool, str]:
    """(True, "") if the source may be asked now, otherwise (False, why not)."""
    mine = log[log.series_id == series_id]
    if len(mine):
        last = mine.iloc[-1]
        if refresh_plan.is_refusal(last.status) and now - last.run_utc < WAIT_AFTER_REFUSAL:
            return False, "the source refused the last request; waiting a week"
        if now - last.run_utc < WAIT_BETWEEN_REQUESTS:
            return False, "already asked in the last 20 hours"
    if next_release and now.date().isoformat() < next_release:
        return False, f"next figures expected {next_release}"
    return True, ""


def save(series_id: str, df: pd.DataFrame) -> str:
    """Save the latest copy, and a dated copy if anything changed. Returns the status for the log."""
    text = df.to_csv(index=False)
    path = PROCESSED / f"{series_id}.csv"
    if path.exists():
        lost = set(pd.read_csv(path, dtype=str).date) - set(df.date)
        if lost:      # a cut-off or rearranged file must never replace good history
            raise ValueError(f"the new file lacks {len(lost)} dates we already have (first {min(lost)})")
        if path.read_text(encoding="utf-8") == text:
            return "no change"
    path.write_text(text, encoding="utf-8")
    folder = VINTAGES / series_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{date.today().isoformat()}.csv").write_text(text, encoding="utf-8")
    return "updated"


def read_metadata() -> pd.DataFrame:
    if METADATA.exists():
        return pd.read_csv(METADATA, dtype=str).fillna("")
    return pd.DataFrame(columns=["series_id", "title", "units", "source_url", "first_date", "last_date",
                                 "next_release", "last_changed"])


def stored(series_id: str) -> pd.DataFrame | None:
    path = PROCESSED / f"{series_id}.csv"
    return pd.read_csv(path) if path.exists() else None


def log_fetch(series_id: str, status: str) -> None:
    row = pd.DataFrame([{"run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "series_id": series_id, "status": " ".join(status.split())}])
    row.to_csv(FETCH_LOG, mode="a", header=not FETCH_LOG.exists(), index=False)


def run(source) -> None:
    """Ask one source, if it is due. Whatever goes wrong is logged and printed; it never stops the run."""
    sid = source.SERIES_ID
    try:
        meta = read_metadata().set_index("series_id")
        expected = meta.next_release.get(sid, "") if stored(sid) is not None else ""
        ok, why = may_ask(sid, datetime.now(timezone.utc), refresh_plan.read_log(FETCH_LOG), expected)
        if not ok:
            print(f"{sid}: not requested ({why}).")
            return
        df, next_release = source.fetch()
        # Round-trip through text, so new and stored tables are compared in the same form.
        df = pd.read_csv(io.StringIO(df.to_csv(index=False)))
        status = save(sid, df)
        row = {"title": source.TITLE, "units": source.UNITS, "source_url": source.PAGE,
               "first_date": df.date.iloc[0], "last_date": df.date.iloc[-1], "next_release": next_release.isoformat(),
               "last_changed": date.today().isoformat() if status == "updated" else meta.last_changed.get(sid, "")}
        meta = meta[meta.index != sid]
        meta = pd.concat([meta, pd.DataFrame([row], index=pd.Index([sid], name="series_id"))])
        meta.sort_index().to_csv(METADATA)
        print(f"{sid}: {status}, latest {df.iloc[-1].to_dict()}, next expected {next_release}")
    except NotYetPublished as e:
        status = f"no change: {e}"
        print(f"{sid}: {status}")
    except Exception as e:
        status = f"FAILED: {e}"
        print(f"::warning::{sid}: {status}. The stored data is kept.")
    log_fetch(sid, status)
