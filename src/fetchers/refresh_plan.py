"""
Refresh plan: decides what is worth downloading today, so we don't ask for data that has not changed.

The rules (approved plan, 2026-12-23):
  FRED  Every series is refreshed once a week, after the Thursday claims release (8:30 am Eastern). On other weekdays
        a series is downloaded only if FRED lists a release of it on or after the day we last downloaded it. Because
        that includes the same day, a series is looked at once more after its release, which catches late postings.
        Daily series (Treasury yields) don't start a refresh by themselves; they come along whenever one happens.
        Nor do series the site does not show yet (catalog status "collected"): there would be nothing to publish.
  DOL   oui.doleta.gov is asked at most once a week for the weekly files and once a month for the monthly and
        quarterly ones (see may_ask_dol). After a refusal (403) nothing more is asked until the next Thursday.

data/fetch_log.csv is the memory: every download attempt is a row there. If a Thursday run is dropped or late, the
next run sees that the weekly refresh is still owed and does it, so nothing depends on the exact start time.

Run (needs the FRED key):
    python src/fetchers/refresh_plan.py          # what is due now
    python src/fetchers/refresh_plan.py --all    # everything (a manual run)
In GitHub Actions it also writes two outputs for the next jobs: due = true / false, and series = the FRED IDs.
"""

import os
import re
import sys
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

EASTERN = ZoneInfo("America/New_York")
RELEASE_TIME = time(8, 30)          # weekly claims come out Thursday 8:30 am Eastern
DOL_WEEKLY = ("DOL_ETA539_NATIONAL", "DOL_AR539")
DOL_MONTHLY = ("DOL_AR5159", "DOL_AR218")     # states file these through mid-month, so ask after the third Thursday
DOL_SOURCES = DOL_WEEKLY + DOL_MONTHLY


# ===========================================================================
# Pure rules (tested in tests/test_refresh_plan.py)
# ===========================================================================
def last_thursday(now: datetime) -> datetime:
    """The most recent Thursday 8:30 am Eastern that has already passed."""
    local = now.astimezone(EASTERN)
    day = local.date() - timedelta(days=(local.weekday() - 3) % 7)
    moment = datetime.combine(day, RELEASE_TIME, EASTERN)
    return moment if moment <= local else datetime.combine(day - timedelta(days=7), RELEASE_TIME, EASTERN)


def last_third_thursday(now: datetime) -> datetime:
    """The most recent third Thursday of a month, 8:30 am Eastern, that has already passed."""
    moment = last_thursday(now)
    while not 15 <= moment.day <= 21:
        moment = datetime.combine(moment.date() - timedelta(days=7), RELEASE_TIME, EASTERN)
    return moment


def is_refusal(status: str) -> bool:
    """DOL said "you may not" (401, 403) or "too many requests" (429)."""
    return re.match(r"FAILED: (401|403|429) ", status) is not None


def may_ask_dol(log: pd.DataFrame, series_id: str, now: datetime) -> tuple[bool, str]:
    """(True, "") if this DOL file may be requested now, otherwise (False, why not)."""
    thursday = last_thursday(now)
    dol = log[log.series_id.isin(DOL_SOURCES)]
    recent = dol[dol.run_utc >= thursday]
    if recent.status.map(is_refusal).any():
        return False, "DOL refused a request since the last Thursday release; next try after the next one"
    since = thursday if series_id in DOL_WEEKLY else last_third_thursday(now)
    mine = dol[(dol.series_id == series_id) & (dol.run_utc >= since)]
    if (~mine.status.str.startswith("FAILED")).any():
        return False, f"already downloaded since {since:%a %b} {since.day}"
    return True, ""      # not asked yet, or DOL had a server error, which is worth another try on the next run


def last_success(log: pd.DataFrame, series_id: str) -> pd.Timestamp | None:
    ok = log[(log.series_id == series_id) & ~log.status.str.startswith("FAILED")]
    return ok.run_utc.max() if len(ok) else None


def due_series(series: dict[str, dict], last_ok: dict, releases: dict[int, str], now: datetime) -> list[str]:
    """FRED series to download now.
    series    {id: {"frequency": ..., "release_id": int or None, "hidden": True if not on the site yet}}
    last_ok   {id: time of the last successful download} (missing = never)
    releases  {release_id: latest release date 'YYYY-MM-DD'}"""
    thursday = last_thursday(now)
    due, along = [], []       # along = only if something else is due
    for sid, info in series.items():
        done = last_ok.get(sid)
        if done is None or done < thursday:
            due.append(sid)
        elif "daily" in str(info.get("frequency", "")).lower():
            along.append(sid)
        elif (released := releases.get(info.get("release_id"))) and \
                released >= done.astimezone(EASTERN).date().isoformat():
            (along if info.get("hidden") else due).append(sid)
    return due + along if due else []


# ===========================================================================
# Reading our files and FRED
# ===========================================================================
def read_log(path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame({"run_utc": pd.Series(dtype="datetime64[ns, UTC]"),
                             "series_id": pd.Series(dtype=str), "status": pd.Series(dtype=str)})
    log = pd.read_csv(path, dtype=str)
    log["run_utc"] = pd.to_datetime(log.run_utc, utc=True, format="ISO8601")
    return log.fillna({"status": ""})


def recent_releases(key: str, since: str, today: str) -> dict[int, str]:
    """{release_id: latest date} for every FRED release between two dates: one question instead of 190."""
    from fred_fetcher import fred_get
    out, offset = {}, 0
    while True:
        page = fred_get("releases/dates", {"realtime_start": since, "realtime_end": today, "limit": 1000,
                                           "offset": offset, "order_by": "release_date", "sort_order": "asc"}, key)
        for r in page["release_dates"]:
            out[int(r["release_id"])] = max(r["date"], out.get(int(r["release_id"]), ""))
        offset += 1000
        if offset >= int(page.get("count", 0)):
            return out


def main(args: list[str]) -> int:
    from fred_fetcher import LOG_FILE, PROCESSED, load_api_key, series_to_fetch
    now = datetime.now(timezone.utc)
    ids = list(series_to_fetch())
    shown = series_to_fetch(statuses=("active", "summary"))
    if "--all" in args:
        due = ids
    else:
        log = read_log(LOG_FILE)
        ok = log[~log.status.str.startswith("FAILED")]
        last_ok = ok.groupby("series_id").run_utc.max().to_dict()
        meta = pd.read_csv(PROCESSED / "_metadata.csv").set_index("series_id")
        series = {}
        for sid in ids:
            row = meta.loc[sid] if sid in meta.index else {}
            rel = row.get("release_id")
            series[sid] = {"frequency": row.get("frequency", ""), "release_id": int(rel) if pd.notna(rel) else None,
                           "hidden": sid not in shown}
        try:
            since = min((t for s, t in last_ok.items() if s in series), default=pd.Timestamp(now))
            since = max(since, pd.Timestamp(now) - pd.Timedelta(days=8))
            releases = recent_releases(load_api_key(), since.astimezone(EASTERN).date().isoformat(),
                                       now.astimezone(EASTERN).date().isoformat())
        except Exception as e:      # FRED unreachable: the weekly rule still works; the next run asks again
            print(f"::warning::FRED's release list could not be read ({e}); using the weekly rule only.")
            releases = {}
        due = due_series(series, last_ok, releases, now)

    print(f"{len(due)} of {len(ids)} FRED series are due." if due else "Nothing is due: no download, no publishing.")
    if due and len(due) < len(ids):
        print("  " + " ".join(due))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"due={'true' if due else 'false'}\nseries={' '.join(due)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
