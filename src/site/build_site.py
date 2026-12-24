"""
Build the Unemployment Watch website (a folder of plain HTML files) from our data files.

What it does, step by step:
  1. Builds each page's content with its own module:
       summary.py     -> index.html        (one sentence, five status tiles, what changed, what to watch, 1 chart)
       job_losses.py  -> job-losses.html   (Losses: "What changed this week", claims tiles, charts)
       hiring.py      -> hiring.html       (status, hires / quits / layoffs, industries, early signs)
       duration.py    -> duration.html     (Duration watch, benefit tiles, charts)
       recession.py   -> recession.html    (Recession & Fed: four gauges, the Fed, our forecast ranges, the leading.py table)
       ai_work.py     -> ai-work.html      (AI & Work: what to watch; caution first, no status)
       economy.py     -> economy.html      (Economy & Credit: late payments, income, growth, prices)
       states.py      -> states.html       (map, tiles, state table, 3 charts) + assets/states.json
       downloads.py   -> data.html         (Data for Analysts) + every CSV / XLSX under site/data/
       about.py       -> about.html        (Methods: definitions, sources, updates, revisions, the early-warning score)
     outlook.py holds the model output that recession.py and about.py show; overview.py holds pieces of the earlier
     front page that several pages show. Addresses that no longer have a page (outlook.html, leading.html) become
     small forwarding pages: config/moved_pages.csv says where each old section went.
     Shared pieces (reading data, formats, chart builders) live in common.py. A small "page not found" page
     (404.html) is written too.
  2. Adds the shared frame every page has: the freshness line, the stale-data badge (from the
     health check), the time control, the release calendar and the footer.
  3. Fills in the HTML templates in src/site/templates/ with Jinja2 (a fill-in-the-blanks tool:
     the template has {{ placeholders }} and Python supplies the values). Plotly charts are drawn in
     the reader's browser by plotly.js from the chart descriptions Python writes into each page.
  4. Writes everything to the site/ folder, which the workflows publish (to Cloudflare Pages through the
     cf-pages branch). site/ is rebuilt from scratch every time and is not stored on main.

If anything goes wrong, the script stops with an error (exit code 1). In the cloud that means the
publish step is skipped and the previous version of the site stays online.

Run (from the project folder):
    python src/site/build_site.py
Preview:
    python -m http.server 8000 --directory site      then open http://localhost:8000
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly
from jinja2 import Environment, FileSystemLoader, select_autoescape

import about
import ai_work
import compare
import downloads
import duration
import economy
import hiring
import job_losses
import outlook
import quarterly
import recession
import states
import summary
from common import PROCESSED, ROOT, claims_weekly, fmt_date, fmt_month, fred, is_estimate, is_preliminary

HERE = Path(__file__).resolve().parent
OUT = ROOT / "site"
CENTRAL = ZoneInfo("America/Chicago")
EASTERN = ZoneInfo("America/New_York")    # release times are published in Eastern Time

# Page-wide time control. Recession views run from about a year before each NBER recession to about
# two years after it ends (decision log, 2026-11-07).
RANGE_BUTTONS = [("1y", "1Y"), ("2y", "2Y"), ("5y", "5Y"), ("10y", "10Y"), ("20y", "20Y"), ("max", "Max")]
RECESSION_VIEWS = [
    {"key": "2001", "label": "2001", "start": "2000-01-01", "end": "2003-12-31"},
    {"key": "2008-09", "label": "2008–09", "start": "2007-01-01", "end": "2011-12-31"},
    {"key": "2020", "label": "2020", "start": "2019-01-01", "end": "2022-12-31"},
]
DEFAULT_RANGE = "5y"

# The menu, in order: (group, key, label, file). Pages in the same group stand together under its name.
NAV = [("", "summary", "Summary", "index.html"),
       ("Job Market", "job-losses", "Losses", "job-losses.html"), ("Job Market", "hiring", "Hiring", "hiring.html"),
       ("Job Market", "duration", "Duration", "duration.html"),
       ("", "recession", "Recession & Fed", "recession.html"), ("", "ai-work", "AI & Work", "ai-work.html"),
       ("", "economy", "Economy & Credit", "economy.html"), ("", "states", "States", "states.html"),
       ("", "data", "Data for Analysts", "data.html"), ("", "about", "Methods", "about.html")]
# Old pages (config/moved_pages.csv): the name they had, and the plain links shown when the browser runs no scripts
MOVED = {"outlook.html": ("Outlook", [("recession.html?range=max#forecast-ranges", "Unemployment rate with forecast ranges, forecasts and triggers"),
                                      ("about.html#score", "Early-warning score, track record and methodology")]),
         "leading.html": ("Leading", [("recession.html#indicators", "All leading indicators in one table"),
                                      ("recession.html", "Yield curve, financial conditions and bank lending"),
                                      ("hiring.html", "Temporary help, factory hours and part-time work"),
                                      ("economy.html", "Building permits, factory surveys and consumer sentiment")])}


# ===========================================================================
# The shared frame: freshness line, stale badge, release calendar
# ===========================================================================
def freshness(built: datetime) -> dict:
    claims = claims_weekly()

    def latest_week(rate_col, source_col, label):
        """'initial claims week ending Oct 31, 2026 (advance)'. While DOL's release is delayed (stage 4c):
        'initial claims week ending Oct 24, 2026 (official) · Oct 31 – Nov 7 estimated from state filings'."""
        have = claims.dropna(subset=[rate_col])
        est = have[have[source_col].map(is_estimate)]
        last = have[~have[source_col].map(is_estimate)].iloc[-1]
        text = f"{label} week ending {fmt_date(last.week_ended)}"
        if len(est):
            first, end = est.week_ended.min(), est.week_ended.max()
            span = fmt_date(first) if first == end else f"{first:%b} {first.day} – {fmt_date(end)}"
            text += f" (last published) · {span} estimated from state filings"
        elif is_preliminary(last[source_col]):
            text += " (" + last[source_col].split(",")[1].strip() + ")"
        return text

    ur = fred("UNRATE")
    local = built.astimezone(CENTRAL)
    return {
        "claims": latest_week("ic_rate_sa", "source_initial", "initial claims") + " · "
                  + latest_week("cc_rate_sa", "source_continued", "continuing claims"),
        "unemployment": f"unemployment rate {fmt_month(ur.index[-1])}",
        "updated": f"site updated {fmt_date(local)} {local:%I:%M %p}".replace(" 0", " ")
                   + " CT (refreshed when new figures are published; also rebuilt when the site changes)",
    }


def stale_badge() -> dict | None:
    """Warning badge if the health check lists any stale or missing series."""
    path = PROCESSED / "series_health.csv"
    if not path.exists():
        return {"count": None, "text": "Data health check not available", "list": ""}
    h = pd.read_csv(path, dtype=str).fillna("")
    if "on_site" in h:
        h = h[h["on_site"] != "no"]      # series collected for later pages: not shown, so no badge
    # h["flags"], not h.flags: pandas DataFrames already have a built-in attribute called .flags
    stale = h[h["flags"].str.contains("stale|no data", regex=True) | (h["status"] == "FAIL")]
    if stale.empty:
        return None
    names = ", ".join(stale.series_id.astype(str).tolist())
    n = len(stale)
    return {"count": n, "text": f"{n} series stale", "list": f"Stale or missing: {names}"}


def upcoming_release(next_date: str, following_date: str, time_et: str, built: datetime) -> str:
    """The first of the two scheduled dates whose release time is still ahead when the site is built ('' if none).

    The fetcher lists dates from "today" onward, so on release day the file still names today after the release
    is out. Here a date counts as passed once its release time (Eastern) has gone by.
    """
    for day in (next_date, following_date):
        if day:
            released = datetime.strptime(f"{day} {time_et}", "%Y-%m-%d %I:%M %p").replace(tzinfo=EASTERN)
            if released > built:
                return day
    return ""


def bls_dates(release: str) -> list[str]:
    """BLS's own published dates for a release (config/bls_release_dates.csv), used when FRED lists none."""
    d = pd.read_csv(ROOT / "config" / "bls_release_dates.csv", comment="#", dtype=str)
    return sorted(d[d.release == release.split(" (")[0]].date)


def release_calendar(built: datetime, path: Path = PROCESSED / "release_calendar.csv") -> list[dict]:
    if not path.exists():
        return []
    cal = pd.read_csv(path, dtype=str).fillna("")
    # The Chicago Fed indicators are not shown on the site (terms of use unconfirmed), so neither is their date.
    cal = cal[~cal.release.str.startswith("Chicago Fed")]
    rows = []
    for r in cal.itertuples(index=False):
        day = upcoming_release(r.next_date, r.following_date, r.time_et, built)
        if not day and r.time_et:      # FRED lists nothing ahead
            day = next((d for d in bls_dates(r.release) if upcoming_release(d, "", r.time_et, built)), "")
        if day:
            next_txt = f"{pd.Timestamp(day):%a}, {fmt_date(day)}"
        # detail is filled only when the schedule was read. If it was, and it listed nothing later, say that;
        # a failed read, or a file so old that both its dates have passed, is just "not available".
        elif r.detail and not r.following_date:
            next_txt = "next date not yet posted"
        else:
            next_txt = "date not available"
        rows.append({"release": r.release, "next": next_txt, "time": r.time_et + " ET" if day else "",
                     "detail": r.detail, "url": r.source_url, "sort": day or "9999"})
    return sorted(rows, key=lambda x: x["sort"])


# The Summary page's one chart has its own switch: (key, label). "recessions" runs from 2000 to today.
SUMMARY_VIEWS = [("2y", "2 years"), ("10y", "10 years"), ("recessions", "Past recessions")]
WATCH_NEXT = {"Weekly jobless claims": "weekly claims", "Jobs report": "jobs report", "JOLTS": "job openings and hires"}


def next_releases(calendar: list[dict]) -> list[dict]:
    """'What to watch next': the dated releases, soonest first."""
    return [{"when": f"{pd.Timestamp(r['sort']):%a, %b} {pd.Timestamp(r['sort']).day}", "what": WATCH_NEXT[r["release"].split(" (")[0]]}
            for r in calendar if r["sort"] != "9999" and r["release"].split(" (")[0] in WATCH_NEXT]


def moved_pages() -> pd.DataFrame:
    """Old addresses and their new ones. Only whole lines are comments here: the addresses themselves contain a #."""
    path = ROOT / "config" / "moved_pages.csv"
    head = sum(line.startswith("#") for line in path.read_text(encoding="utf-8").splitlines())
    return pd.read_csv(path, skiprows=head, dtype=str, keep_default_na=False)


def page_data(charts: list[dict], built: datetime, default_range: str = DEFAULT_RANGE, views: list = ()) -> str:
    """Everything the browser script (site.js) needs, embedded in the page as JSON."""
    return json.dumps({
        "today": built.astimezone(CENTRAL).strftime("%Y-%m-%d"),
        "defaultRange": default_range,
        "recessionViews": RECESSION_VIEWS + list(views),
        "charts": [{k: c.get(k) for k in ("id", "title", "figure", "table", "fixed", "zero", "downloadable", "ahead",
                                          "whatif_ahead", "quarterly") if c.get(k) is not None or k != "quarterly"} for c in charts],
    }, separators=(",", ":"), allow_nan=False)


# ===========================================================================
# Write the site
# ===========================================================================
def main() -> None:
    built = datetime.now(timezone.utc)
    frame = {
        "nav": NAV,
        "freshness": freshness(built),
        "badge": stale_badge(),
        "range_buttons": RANGE_BUTTONS,
        "recession_views": RECESSION_VIEWS,
        "default_range": DEFAULT_RANGE,
        "has_charts": True,          # the Data page sets this to False (no time control, no plotly.js)
    }

    # Build every page's content before touching site/, so a failure leaves the old folder alone.
    su = summary.build(built)
    calendar = release_calendar(built)
    recessions = {"key": "recessions", "label": "Past recessions", "start": "2000-01-01",
                  "end": built.astimezone(CENTRAL).strftime("%Y-%m-%d")}
    ou = outlook.build(built)
    jl = job_losses.build(built)
    du = duration.build(built)
    st = states.build(built)
    # Quarterly figures (redesign stage 5): the Level / QoQ / YoY view of the charts, the Data page table and the file
    quarters = quarterly.build_table(charts_too=True)
    hi, re, ec, ai = hiring.build(built, jl), recession.build(built, ou), economy.build(built), ai_work.build(built)
    for page in (jl, du, hi, re, ec, ai):
        page["show_control"] = quarterly.add_to_charts(page["charts"], quarters) > 0
    pages = [
        ("summary.html", "index.html",
         {**frame, **su, "page": "summary", "title": "Summary", "next_releases": next_releases(calendar),
          "chart_views": SUMMARY_VIEWS, "default_range": "2y",
          "page_data": page_data(list(su["charts"].values()), built, "2y", [recessions])}, len(su["charts"])),
        ("charts_page.html", "job-losses.html",
         {**frame, **jl, "page": "job-losses", "title": "Job Losses",
          "heading": "Job losses: how many people are losing jobs",
          "page_data": page_data(jl["charts"], built)}, len(jl["charts"])),
        ("charts_page.html", "duration.html",
         {**frame, **du, "page": "duration", "title": "Duration",
          "heading": "Duration: how long unemployment lasts",
          "page_data": page_data(du["charts"], built)}, len(du["charts"])),
        ("states.html", "states.html",
         {**frame, **st, "page": "states", "title": "States",
          "page_data": page_data(st["charts"], built)}, len(st["charts"])),
    ]

    for template, out_name, key, title, heading, content in (
            ("topic.html", "hiring.html", "hiring", "Hiring", "Hiring: how easy it is to find a job", hi),
            ("recession.html", "recession.html", "recession", "Recession & Fed", "", re),
            ("topic.html", "economy.html", "economy", "Economy & Credit", "Economy and credit", ec),
            ("topic.html", "ai-work.html", "ai-work", "AI & Work", "AI and work: what to watch", ai)):
        pages.append((template, out_name, {**frame, **content, "page": key, "title": title, "heading": heading,
                                           "page_data": page_data(content["charts"], built)}, len(content["charts"])))

    # Start from an empty site/ folder so nothing old lingers.
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "assets").mkdir(parents=True)
    for f in (HERE / "static").iterdir():
        shutil.copy(f, OUT / "assets" / f.name)
    # plotly.js ships inside the Python plotly package, so the browser version always matches.
    shutil.copy(Path(plotly.__file__).parent / "package_data" / "plotly.min.js", OUT / "assets" / "plotly.min.js")
    # States page: per-state history behind its map, tiles and table (read in the browser by states.js)
    print(f"  assets/states.json {states.write_payload(OUT / 'assets')} KB")

    # Every download file (CSV / XLSX) and the Data page's table
    dl = downloads.build(OUT)
    rows = dl["rows"]
    offered = quarterly.offered(quarters)
    quarterly.write_files(OUT / "data" / "quarterly", offered)
    dl["quarterly"] = {**quarterly.page_table(offered), "n_measures": offered.measure_id.nunique()}
    dl["compare"] = compare.build(OUT)
    dl["n_files"] += 3
    pages.append(("data.html", "data.html",
                  {**frame, **dl, "page": "data", "title": "Data for Analysts", "has_charts": False,
                   "pages": sorted({r["page_label"] for r in rows}), "sources": sorted({r["source"] for r in rows}),
                   "frequencies": [f for f in ("daily", "weekly", "monthly", "quarterly")
                                   if any(r["frequency"] == f for r in rows)],
                   "page_data": page_data([], built)}, 0))
    # Methods opens on the full score history (since 1980): time control starts at Max. No model output, no charts.
    ab = about.build(ou)
    pages.append(("about.html", "about.html",
                  {**frame, **ab, "page": "about", "title": "Methods", "default_range": "max", "has_charts": bool(ab["charts"]),
                   "time_beside_chart": True,
                   "calendar": calendar, "page_data": page_data(ab["charts"], built, "max")}, len(ab["charts"])))
    print(f"  data/              {dl['n_files']} download files ({len(rows)} series / files, "
          f"{len(dl['excluded'])} excluded by licence)")

    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]))
    for template, out_name, context, n_charts in pages:
        (OUT / out_name).write_text(env.get_template(template).render(**context), encoding="utf-8")
        print(f"  {out_name:<18} {n_charts} charts")
    # Old addresses: a small page that opens the new one at the right section, with the same ?settings
    moved = moved_pages()
    for old, rows_ in moved.groupby("old_page"):
        title, links = MOVED[old]
        (OUT / old).write_text(env.get_template("moved.html").render(
            title=title, links=links, sections=dict(zip(rows_.section, rows_.new)),
            default_range=rows_[rows_.section == ""].range.iloc[0]), encoding="utf-8")
        print(f"  {old:<18} forwards {len(rows_)} old addresses")
    # "Page not found". Without a 404.html, Cloudflare Pages answers any wrong address with the home page.
    (OUT / "404.html").write_text(env.get_template("404.html").render(site_url=downloads.SITE_URL), encoding="utf-8")

    size_kb = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1024
    print(f"Site built in {OUT} ({size_kb:,.0f} KB, {len(pages)} pages).")


if __name__ == "__main__":
    main()
