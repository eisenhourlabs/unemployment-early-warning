"""
Check the built website in a real browser (run on your PC after build_site.py).

It serves the site/ folder on a local address, opens every page linked in the menu in Chromium
without a window (Playwright downloads and drives the browser), and checks on each page:
  1. the page loads with no browser errors;
  2. every chart has real data and its last date matches the data behind it;
  3. every time-control button sets every chart's dates (fixed-view charts stay put), rescales the
     y-axis to the visible data (keeping zero in view where it should), and records the range in the
     page address; a shared link opens the same range;
  4. the CSV and image downloads work;
  5. at phone width (400 px) nothing is wider than the screen and charts sit in one column.
Plus, once: custom dates and dark mode. The Summary page (first in the bar) has its own check instead: at most 250 words before
anything is opened, five tiles with status words and icons, the chart switch, the boxes, the credits, phone width, and that
nothing from the old front page (redesign stage 4) or the Outlook and Leading pages (stage 6) was lost. The menu at four widths and
every old address with its settings (stage 6). States page (Phase 4): map, tiles and table follow the end of
the time setting, the National / Weighted switch, sorting, hand-checked numbers and the wording rule. Phase 3 (the score on Methods, forecasts on Recession & Fed): every colour has its text label
and icon; forecast elements (fans, nowcast, FOMC marker) show only when the time range includes today; the what-if
toggle shows and hides the stress paths.
Screenshots (desktop and phone, per page) are saved to the folder given (default: site_check/ in your
temp folder).

Setup once (WSL, in your own terminal):
    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/playwright install --only-shell chromium      (repeat after a Playwright version change)
    sudo apt-get install -y libnss3 libnspr4 libasound2t64 fonts-liberation
Run:         .venv/bin/python src/checks/check_site.py [screenshot folder]
Exit code 1 if any check fails.
"""

import functools
import http.server
import json
import re
import sys
import tempfile
import threading
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
# --part 1/2 and --part 2/2 split the checks between two runs that can go side by side; without it everything runs.
PART = (1, 1)
if "--part" in sys.argv:
    at = sys.argv.index("--part")
    PART = tuple(int(n) for n in sys.argv[at + 1].split("/"))
    del sys.argv[at:at + 2]
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "site_check"

failures = []


def check(ok: bool, what: str) -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {what}")
    if not ok:
        failures.append(what)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    """The standard file server, without a log line for every request."""

    def log_message(self, *args):
        pass


class QuietServer(http.server.ThreadingHTTPServer):
    """Ignores the browser hanging up mid-download; reports every other server error."""

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def serve() -> str:
    """Start a small web server for site/ on a free port, in the background. Returns its address."""
    handler = functools.partial(QuietHandler, directory=str(SITE))
    server = QuietServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/"


# JavaScript run inside the page: for each chart, its x-range, y-range, and the min/max of the
# visible data between those dates (to confirm the y-axis was rescaled to the window).
STATE_JS = """() => [...document.querySelectorAll('.chart')].map(gd => {
  const r = gd.layout.xaxis.range.map(v => String(v).slice(0, 10));
  let lo = Infinity, hi = -Infinity, n = 0, last = '';
  gd.data.forEach(tr => {
    const m = tr.meta || {};
    if (tr.visible === 'legendonly' || tr.visible === false || !tr.y || m.noscale) return;
    tr.x.forEach((x, i) => {
      x = String(x).slice(0, 10); const y = tr.y[i];
      if (y !== null && x > last && !m.forecast && !m.ref) last = x;   // reference lines are not data
      const always = tr.meta && tr.meta.ref;
      if (y === null || (!always && (x < r[0] || x > r[1]))) return;
      n++; lo = Math.min(lo, y); hi = Math.max(hi, y);
    });
  });
  return {id: gd.id, x: r, y: gd.layout.yaxis.range, lo, hi, n, last, bg: gd.layout.paper_bgcolor};
})"""


def years_before(d: str, n: int) -> str:
    y, m, dd = map(int, d.split("-"))
    try:
        return date(y - n, m, dd).isoformat()
    except ValueError:   # Feb 29
        return date(y - n, m, 28).isoformat()


TODAY = None   # the page's "today" (set per page)


def view_end(spec, x1, whatif=False):
    """Where a chart's x-axis should end: charts with a forecast run on to its end in today's view (and to the
    end of the what-if paths while those are shown), as site.js does."""
    ahead, wa = spec.get("ahead") or "", spec.get("whatif_ahead") or ""
    if not (ahead or wa) or x1 < TODAY:
        return x1
    end = wa if whatif and wa > ahead else (ahead or x1)
    return max(end, x1)


def first_x(spec):
    return min(str(tr["x"][0])[:10] for tr in spec["figure"]["data"] if tr.get("x"))


def expect_window(state, specs, x0, x1, label):
    """Every chart shows [x0, x1] (fixed-view charts keep their own range) and its y-axis hugs the
    visible data: covers it, includes zero where required, and adds no more than 25% extra."""
    for c, spec in zip(state, specs):
        want = spec["fixed"] or [x0, view_end(spec, x1)]
        check(c["x"] == want, f"{label}: {c['id']} shows {want[0]} to {want[1]} (got {c['x'][0]} to {c['x'][1]})")
        if c["n"]:
            lo, hi = c["lo"], c["hi"]
            if spec["zero"]:
                lo, hi = min(lo, 0), max(hi, 0)
            y0, y1 = c["y"]
            fits = y0 <= lo and y1 >= hi and (y1 - y0) <= (hi - lo) * 1.25 + 1e-9
            check(fits, f"{label}: {c['id']} y-axis {y0:.2f} to {y1:.2f} fits visible data {lo:.2f} to {hi:.2f}")


def check_page(browser, url, name, shots_prefix, first_page):
    page = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    print(f"\n=== {name} ===\nLoad")
    page.goto(url)
    page.wait_for_selector("body[data-ready=true]", timeout=30000)
    global TODAY
    pdata = json.loads(page.locator("#page-data").text_content())
    specs, today = pdata["charts"], pdata["today"]
    TODAY = today
    state = page.evaluate(STATE_JS)
    check(not errors, f"no browser errors {errors[:3] if errors else ''}")
    check(len(state) == len(specs) and len(state) > 0, f"{len(state)} charts drawn")
    for c, spec in zip(state, specs):
        rows = [r for r in spec["table"]["rows"] if r[2 if spec["fixed"] and len(r) > 2 else 1] is not None]
        check(c["n"] > 10, f"{c['id']}: {c['n']} data points in view")
        if not spec["fixed"]:
            check(c["last"] == rows[-1][0], f"{c['id']}: last date on chart {c['last']} = last date in data {rows[-1][0]}")
    if pdata["defaultRange"] == "max":
        for c, spec in zip(state, specs):
            want = spec["fixed"] or [first_x(spec), view_end(spec, today)]
            check(c["x"] == want, f"default Max: {c['id']} shows {want[0]} to {want[1]} (got {c['x']})")
    else:
        expect_window(state, specs, years_before(today, 5), today, "default 5Y")
    page.screenshot(path=str(SHOTS / f"{shots_prefix}_desktop.png"), full_page=True)

    print("Drag-zoom and no runaway redraws")
    target = next(s for s in specs if not s["fixed"])["id"]
    baseline_x0 = next(c for c in state if c["id"] == f"chart-{target}")["x"][0]
    page.locator(f"#chart-{target}").scroll_into_view_if_needed()   # the mouse can only drag what is on screen
    box = page.locator(f"#chart-{target} .nsewdrag").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.55, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.85, box["y"] + box["height"] / 2, steps=8)
    page.mouse.up()
    page.wait_for_timeout(600)
    zoomed = next(c for c in page.evaluate(STATE_JS) if c["id"] == f"chart-{target}")
    check(zoomed["x"][0] > baseline_x0, f"drag-zoom on {target} narrows the dates ({zoomed['x']})")
    if zoomed["n"]:
        fits = zoomed["y"][0] <= zoomed["lo"] and zoomed["y"][1] >= zoomed["hi"]
        check(fits, f"drag-zoom on {target} rescales the y-axis to the zoomed dates")
    # Count chart updates over one second: a settled page makes none (a feedback loop would make many).
    n_updates = page.evaluate("""() => new Promise(done => {
      let n = 0; document.querySelectorAll('.chart').forEach(gd => gd.on('plotly_relayout', () => n++));
      setTimeout(() => done(n), 1000); })""")
    check(n_updates == 0, f"no chart keeps redrawing itself ({n_updates} updates in 1 second)")
    page.goto(url)
    page.wait_for_selector("body[data-ready=true]")

    print("Time control buttons")
    views = {v["key"]: (v["start"], v["end"]) for v in pdata["recessionViews"]}
    for key, years in [("1y", 1), ("2y", 2), ("10y", 10), ("20y", 20), ("max", None)] + [(k, None) for k in views]:
        page.click(f".timecontrol > button[data-range='{key}']")
        page.wait_for_timeout(300)
        state = page.evaluate(STATE_JS)
        check(f"range={key}" in page.url, f"{key}: address records ?range={key}")
        if key in views:
            expect_window(state, specs, *views[key], key)
        elif years:
            expect_window(state, specs, years_before(today, years), today, key)
        else:   # Max: each chart from its own first date
            for c, spec in zip(state, specs):
                want = spec["fixed"] or [first_x(spec), view_end(spec, today)]
                check(c["x"] == want, f"max: {c['id']} shows {want[0]} to {want[1]} (got {c['x']})")

    print("Shared link")
    page.goto(url + "?range=2008-09")
    page.wait_for_selector("body[data-ready=true]")
    expect_window(page.evaluate(STATE_JS), specs, *views["2008-09"], "link ?range=2008-09")
    page.screenshot(path=str(SHOTS / f"{shots_prefix}_2008.png"), full_page=True)

    print("Downloads")
    for spec in specs:   # licensed charts must not offer any download
        if not spec.get("downloadable", True):
            n_buttons = page.locator(f"[data-csv-menu='{spec['id']}'], [data-png='{spec['id']}']").count()
            check(n_buttons == 0, f"{spec['id']}: no download buttons (licensed data)")
    normal = next(s for s in specs if not s["fixed"] and s.get("downloadable", True))["id"]
    page.click(f"[data-csv-menu='{normal}']")
    with page.expect_download() as dl:
        page.click(f"[data-csv='{normal}'][data-scope='visible']")
    lines = Path(dl.value.path()).read_text().strip().splitlines()
    dates = [l.split(",")[0] for l in lines[1:]]
    check(len(lines) > 10 and dates[0] >= "2007-01-01" and dates[-1] <= "2011-12-31",
          f"CSV visible range ({normal}): {len(lines) - 1} rows, {dates[0]} to {dates[-1]}")
    for spec in specs:
        if spec["fixed"] and spec.get("downloadable", True):
            page.click(f"[data-csv-menu='{spec['id']}']")
            with page.expect_download() as dl:
                page.click(f"[data-csv='{spec['id']}'][data-scope='full']")
            n = len(Path(dl.value.path()).read_text().strip().splitlines()) - 1
            check(n == len(spec["table"]["rows"]), f"CSV years shown ({spec['id']}): {n} rows")
    with page.expect_download() as dl:
        page.click(f"[data-png='{normal}']")
    png = Path(dl.value.path()).read_bytes()
    check(png[:4] == b"\x89PNG" and len(png) > 20000, f"PNG image: {len(png) / 1024:.0f} KB")

    if first_page:
        print("Custom dates")
        page.click(".timecontrol > button[data-range='custom']")
        page.fill("#tc-custom input[name=from]", "2015-03-01")
        page.fill("#tc-custom input[name=to]", "2019-06-30")
        page.click("#tc-custom button[type=submit]")
        page.wait_for_timeout(300)
        check("from=2015-03-01" in page.url and "to=2019-06-30" in page.url, "custom: address records from/to")
        expect_window(page.evaluate(STATE_JS), specs, "2015-03-01", "2019-06-30", "custom")

        print("Dark mode")
        page.goto(url)
        page.wait_for_selector("body[data-ready=true]")
        page.click("#theme-toggle")
        page.wait_for_timeout(500)
        theme = page.evaluate("document.documentElement.dataset.theme")
        bgs = {c["bg"] for c in page.evaluate(STATE_JS)}
        check(theme == "dark" and bgs == {"#1a1a19"}, f"dark mode: page {theme}, charts {bgs}")
        expect_window(page.evaluate(STATE_JS), specs, years_before(today, 5), today, "dark mode keeps 5Y")
        page.reload()
        page.wait_for_selector("body[data-ready=true]")
        check(page.evaluate("document.documentElement.dataset.theme") == "dark", "dark mode remembered after reload")
        page.click("#theme-toggle")   # back to light

    print("Phone width (400 px)")
    pp = browser.new_context(viewport={"width": 400, "height": 860}, device_scale_factor=2,
                             is_mobile=True, has_touch=True).new_page()
    pp.on("pageerror", lambda e: errors.append(str(e)))
    pp.goto(url)
    pp.wait_for_selector("body[data-ready=true]")
    overflow = pp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check(overflow <= 0, f"phone: page is not wider than the screen (overflow {overflow} px)")
    widths = pp.evaluate("[...document.querySelectorAll('.card')].map(c => Math.round(c.getBoundingClientRect().right))")
    check(max(widths) <= 400, f"phone: every card fits within 400 px (rightmost edge {max(widths)} px)")
    cols = pp.evaluate("getComputedStyle([...document.querySelectorAll('main .grid')].pop()).gridTemplateColumns")
    check(len(cols.split()) == 1, f"phone: charts in one column ({cols})")
    try:   # a review aid, not a check: a very tall page can exceed what a low-memory PC can capture
        pp.screenshot(path=str(SHOTS / f"{shots_prefix}_phone.png"), full_page=True)
    except Exception as e:
        print(f"  note  phone screenshot not saved ({str(e).splitlines()[0]})")
    check(not errors, f"no browser errors at the end {errors[:3] if errors else ''}")
    page.context.close(); pp.context.close()   # free the memory before the next page (low-memory PCs)


def check_data_page(browser, url, base):
    """Data for Analysts page (data.html): links, file contents, filters, licence exclusions, phone layout."""
    import urllib.request

    import pandas as pd
    from openpyxl import load_workbook

    print(f"\n=== data.html ===\nLoad")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(url)
    page.wait_for_selector("#row-count")
    check(not errors, f"no browser errors {errors[:3] if errors else ''}")
    check(page.locator(".timecontrol").count() == 0, "no time control on a page without charts")

    print("Filters")
    total = page.locator("table.files tbody tr").count()
    visible = lambda: page.locator("table.files tbody tr:not([hidden])").count()
    n_state = page.locator("table.files tbody tr[data-state]:not([data-state=''])").count()
    check(visible() == total - n_state, f"default view hides the {n_state} state series ({visible()} of {total} shown)")
    page.check("input[name=states]")
    check(visible() == total, f"'Show state series' shows all {total}")
    page.fill("input[name=q]", "icsa")
    check(0 < visible() < 5, f"search 'icsa' narrows to {visible()} rows")
    page.fill("input[name=q]", "")
    page.select_option("select[name=frequency]", "monthly")
    rows = page.locator("table.files tbody tr:not([hidden])")
    freqs = set(page.eval_on_selector_all("table.files tbody tr:not([hidden])", "els => els.map(e => e.dataset.frequency)"))
    check(freqs == {"monthly"}, f"frequency filter: {rows.count()} monthly rows only ({freqs})")
    page.select_option("select[name=frequency]", "")
    page.uncheck("input[name=states]")
    page.screenshot(path=str(SHOTS / "data_desktop.png"), full_page=True)

    print("Every download link")
    links = page.eval_on_selector_all("a[download]", "els => els.map(e => e.getAttribute('href'))")
    bad = []
    for href in links:
        try:
            with urllib.request.urlopen(base + href, timeout=30) as r:
                if r.status != 200:
                    bad.append(href)
        except Exception as e:
            bad.append(f"{href} ({e})")
    check(not bad, f"{len(links)} download links all answer {bad[:3] if bad else ''}")

    print("File contents")
    mismatched = []
    for href in [l for l in links if l.endswith(".csv") and ("/series/" in l or "/dol/" in l or "/states/" in l)]:
        got = pd.read_csv(SITE / href, dtype=str)
        if "/series/" in href:
            sid = Path(href).stem
            src = pd.read_csv(ROOT / "data" / "processed" / f"{sid}.csv", dtype=str).rename(columns={"value": sid})
        else:   # DOL files (data/processed/dol/) and the States page files (data/processed/states/)
            folder = "states" if "/states/" in href else "dol"
            src = pd.read_csv(ROOT / "data" / "processed" / folder / Path(href).name, dtype=str)
        if not got.fillna("").equals(src.fillna("")):
            mismatched.append(href)
    check(not mismatched, f"every series / DOL / state CSV equals its source file row for row {mismatched[:3]}")
    state_files = sorted(Path(l).name for l in links if "/states/" in l)
    check(state_files == sorted(f"{s}.{x}" for s in ("diffusion_weekly", "state_monthly", "state_weekly",
                                                      "weighted_monthly", "weighted_weekly")
                                for x in ("csv", "xlsx")), f"States downloads: {state_files}")
    leaks = [str(q.relative_to(SITE)) for q in (SITE / "data").rglob("*contribution*")]
    check(not leaks, f"weighted contributions (they list every weighted state) never offered {leaks[:3]}")
    bad_xlsx = []
    for href in [l for l in links if l.endswith(".xlsx")]:
        names = load_workbook(SITE / href, read_only=True).sheetnames
        want = (["Data", "Columns", "About"] if ("/dol/" in href or "/states/" in href or "/derived/" in href or "dol_weekly" in href)
                else ["Daily", "Weekly (Sat)", "Weekly (Fri)", "Monthly", "Quarterly", "Dictionary"] if "everything" in href
                else ["Data", "By quarter", "Measures", "Columns", "Revisions", "About"] if "/quarterly/" in href else ["Data", "About"])
        if names != want:
            bad_xlsx.append(f"{href}: {names}")
    check(not bad_xlsx, f"every XLSX opens with the expected sheets {bad_xlsx[:3]}")

    print("Data dictionary and table columns")
    headers = page.eval_on_selector_all("table.files thead th", "els => els.map(e => e.textContent.trim())")
    check(all(h in headers for h in ["Latest value", "Date", "Updated / checked"]),
          f"table columns include Latest value, Date, Updated / checked ({headers})")
    dd_path = SITE / "data" / "data_dictionary.csv"
    dd = pd.read_csv(dd_path) if dd_path.exists() else pd.DataFrame()
    check(list(dd.columns) == ["file", "column", "definition", "units"],
          f"data/data_dictionary.csv has file, column, definition, units ({list(dd.columns)})")
    dol_rows = page.locator("table.files tbody tr[data-kind='DOL']")
    n_dol = dol_rows.count()
    linked = page.locator("table.files tbody tr[data-kind='DOL'] a[href='data/data_dictionary.csv']").count()
    check(n_dol > 0 and linked == n_dol, f"all {n_dol} DOL rows link to the data dictionary ({linked} linked)")
    dol_files = {Path(l).name for l in links if ("/dol/" in l or "/states/" in l or "/derived/" in l) and l.endswith(".csv")}
    missing = sorted(dol_files - set(dd["file"])) if len(dd) else sorted(dol_files)
    blank = int(dd["definition"].isna().sum() + dd["units"].isna().sum()) if len(dd) else -1
    check(not missing and blank == 0, f"dictionary covers every DOL file, no blank definitions or units {missing}")
    header = next(load_workbook(SITE / "data" / "dol" / "ar539.xlsx", read_only=True)["Columns"].iter_rows(values_only=True))
    check("units" in header, f"DOL XLSX Columns sheet has a units column ({header})")

    print("Licence exclusions")
    with open(ROOT / "config" / "series_catalog.csv", newline="") as f:
        import csv as _csv
        # New York Fed files ("attribution-required") are offered with their credit (decisions.md 2026-12-23)
        blocked = [r["series_id"] for r in _csv.DictReader(f) if r["license"] not in ("public", "attribution-required")]
    blocked += ["CFLMI"]   # the Chicago Fed LMI files are saved as CFLMI*.csv
    leaks = [str(p.relative_to(SITE)) for p in (SITE / "data").rglob("*") if any(b in p.name for b in blocked)]
    for p in (SITE / "data" / "bundles").glob("*.csv"):
        header = p.open().readline()
        leaks += [f"{p.name}: column {b}" for b in blocked if b in header]
    check(not leaks, f"no restricted / unconfirmed series in any download ({', '.join(blocked)}) {leaks[:3]}")

    print("Phone width (400 px)")
    pp = browser.new_context(viewport={"width": 400, "height": 860}, device_scale_factor=2,
                             is_mobile=True, has_touch=True).new_page()
    pp.goto(url)
    pp.wait_for_selector("#row-count")
    overflow = pp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check(overflow <= 0, f"phone: page is not wider than the screen (overflow {overflow} px; the table scrolls inside its box)")
    pp.screenshot(path=str(SHOTS / "data_phone.png"), full_page=False)
    check(not errors, f"no browser errors at the end {errors[:3] if errors else ''}")
    page.context.close(); pp.context.close()   # free the memory before the next page (low-memory PCs)


def check_text_page(browser, url, name):
    """Methods, a long page of text with the score's two charts: loads cleanly, in-page links resolve, the time control
    moves the long chart and the short one stays put, the score downloads, and it fits a phone screen."""
    print(f"\n=== {name} ===")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(url)
    page.wait_for_selector("body[data-ready=true]")
    check(not errors, f"no browser errors {errors[:3] if errors else ''}")
    global TODAY
    pdata = json.loads(page.locator("#page-data").text_content())
    specs, TODAY = pdata["charts"], pdata["today"]
    check([s["id"] for s in specs] == ["score-history", "score-history-long"], f"two charts {[s['id'] for s in specs]}")
    long_ = lambda: next(c for c in page.evaluate(STATE_JS) if c["id"] == "chart-score-history-long")
    check(long_()["x"][0] == first_x(specs[1]) and long_()["x"][0] < "1981", f"opens on the full score history {long_()['x']}")
    page.click(".timecontrol > button[data-range='10y']")
    page.wait_for_timeout(300)
    expect_window(page.evaluate(STATE_JS), specs, years_before(TODAY, 10), TODAY, "10y")
    page.click("[data-csv-menu='score-history-long']")
    with page.expect_download() as dl:
        page.click("[data-csv='score-history-long'][data-scope='full']")
    n = len(Path(dl.value.path()).read_text().strip().splitlines()) - 1
    check(n == len(specs[1]["table"]["rows"]), f"CSV full history of the score: {n} rows")
    anchors = page.eval_on_selector_all("a[href^='#']", "els => els.map(e => e.getAttribute('href').slice(1))")
    missing = [a for a in anchors if page.locator(f"[id='{a}']").count() == 0]
    check(not missing, f"{len(anchors)} in-page links all lead somewhere {missing}")
    # 2026-11-12 (Troy): the site does not link to the project's GitHub repository or issue tracker
    repo_links = page.eval_on_selector_all("a[href*='github.com']", "els => els.map(e => e.href)")
    check(not repo_links, f"no links to GitHub {repo_links[:2]}")
    page.screenshot(path=str(SHOTS / f"{Path(name).stem}_desktop.png"), full_page=True)
    pp = browser.new_context(viewport={"width": 400, "height": 860}, device_scale_factor=2,
                             is_mobile=True, has_touch=True).new_page()
    pp.goto(url)
    pp.wait_for_load_state("networkidle")
    overflow = pp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check(overflow <= 0, f"phone: page is not wider than the screen (overflow {overflow} px)")
    pp.screenshot(path=str(SHOTS / f"{Path(name).stem}_phone.png"), full_page=False)
    page.context.close(); pp.context.close()   # free the memory before the next page (low-memory PCs)


def check_wording() -> None:
    """Words that must not appear on any public page (review 2026-11-07): the term "footprint" and any count
    of states in the page files (since Phase 4 the States page shows counts of states meeting a condition, filled in
    by the browser in [data-count] elements only; check_states tests those), and "IUI" except where it is spelled out as
    "involuntary unemployment insurance (IUI)". Scans each page's full HTML, including the chart data."""
    import re

    print("\n=== Wording on every page ===")
    pages = sorted(SITE.glob("*.html"))
    hits = []
    for p in pages:
        text = p.read_text(encoding="utf-8")
        for pattern, why in [(r"(?i)footprint", "the word footprint"),
                             (r"\b\d+\s+(?:footprint\s+)?states\b", "a count of states"),
                             (r"\(\s*132\s*\)|\b132 state", "the number of state series")]:
            for m in re.finditer(pattern, text):
                hits.append(f"{p.name}: {why}: ...{text[max(0, m.start() - 40):m.end() + 20]}...")
        n_iui = len(re.findall(r"\bIUI\b", text))
        n_spelled = text.count("involuntary unemployment insurance (IUI)")
        if n_iui != n_spelled:
            hits.append(f"{p.name}: {n_iui - n_spelled} 'IUI' without 'involuntary unemployment insurance (IUI)'")
    check(not hits, f"{len(pages)} pages free of 'footprint', state counts and unexplained 'IUI' {hits[:3]}")
    # Review WP2 (2026-11): the 50%+ label is "High" on every page, never "More likely than not"
    old = [p.name for p in pages if re.search(r"(?i)more likely than not", p.read_text(encoding="utf-8"))]
    check(not old, f"no page says 'More likely than not' {old}")
    # 2026-11-12 (Troy): no page links to the project's GitHub repository, issue tracker or account
    repo = [p.name for p in pages if re.search(r"(?i)github\.com/eisenhourlabs", p.read_text(encoding="utf-8"))]
    check(not repo, f"no page links to the GitHub repository {repo}")
    # Without a 404.html, Cloudflare Pages answers any wrong address with the home page
    check((SITE / "404.html").exists(), "404.html ('page not found') is built")
    # Review WP9 (C1, C3, C6, C10, C11): statements the data do not support are gone from every page ...
    banned = r"(?i)before finding work|only the data known|reprinted with permission|every chart on this page|free-to-use"
    gone = [f"{p.name}: {m.group(0)}" for p in pages for m in re.finditer(banned, p.read_text(encoding="utf-8"))]
    check(not gone, f"no page says 'before finding work' / 'only the data known' / 'reprinted with permission' / "
                    f"'every chart on this page' / 'free-to-use' {gone[:3]}")
    # ... and the replacement sentences are where they belong (whitespace collapsed; HTML and chart data both read)
    wanted = {
        "index.html": ["New York Fed Consumer Credit Panel / Equifax", "New York Fed (recession probability)"],
        "about.html": ["except claims, which are today", "On claims as first published the 2022 readings would have",
                         "last 2 years (fixed view)",
                         "apart from later revisions to the claims figures (largest in 2022)",
                         "using only what was known then, apart from later revisions to the claims figures)",
                         "State UI claims as a proxy", "indicators of direction and timing, not measures of that",
                         "Intended use: a regular briefing on labour-market conditions",
                         "not a basis on their own for pricing, reserving or risk limits",
                         "built from public data (one series is shown under its publisher"],
        "duration.html": ["this is the public guide to how long claims last (severity)", "It does not show whether they then found work.",
                          "It covers people receiving state benefits, not all unemployed people.",
                          "they rise with more new claims as well as with longer spells"],
        "job-losses.html": ["this is the public guide to how often claims start (frequency)", "Claims are applications under state rules: a guide to direction and timing.",
                            "so layoffs can rise while payrolls still grow"],
        "economy.html": ["retrieved from FRED, Federal Reserve Bank of St. Louis (https://fred.stlouisfed.org/series/UMCSENT/), accessed",
                         "Shown as a chart with this citation; the data are not offered for download here."],
    }
    missing = []
    for name, phrases in wanted.items():
        text = " ".join((SITE / name).read_text(encoding="utf-8").split())
        missing += [f"{name}: {w}" for w in phrases if w not in text]
    with_control = [p for p in pages if 'class="timecontrol"' in p.read_text(encoding="utf-8")]
    labelled = [p for p in with_control
                if 'aria-label="Time range for the charts on this page"' in p.read_text(encoding="utf-8")]
    check(not missing, f"review WP9 sentences present {missing[:3]}")
    check(with_control and len(labelled) == len(with_control),
          f"time control labelled 'Time range for the charts on this page' on {len(labelled)} of {len(with_control)} pages")
    # Phase 4 (brief): the States page also never says "employer" (other pages use "employers" in the ordinary
    # sense, e.g. "employers usually cut hours before they cut jobs"); the live page is checked in check_states.
    states_html = SITE / "states.html"
    if states_html.exists():
        check(not re.search(r"(?i)employer", states_html.read_text(encoding="utf-8")), "states.html never says 'employer'")


# For each chart: visibility of its forecast elements (meta.today) and what-if paths (meta.whatif), and its x-range.
TODAY_JS = """() => [...document.querySelectorAll('.chart')].map(gd => ({id: gd.id,
  today: gd.data.filter(t => t.meta && t.meta.today && !t.meta.whatif).map(t => t.visible === undefined ? true : t.visible),
  whatif: gd.data.filter(t => t.meta && t.meta.whatif).map(t => t.visible === undefined ? true : t.visible),
  x: gd.layout.xaxis.range.map(v => String(v).slice(0, 10))}))"""


def check_phase3(browser, base) -> None:
    """Early-warning score (Methods), forecasts and triggers (Recession & Fed): colour labels, 'as of' lines, forecast elements only in today's view,
    the what-if toggle, and no blank-value words ('nan', 'None') anywhere on the page."""
    import re

    print("\n=== Phase 3: early-warning score and forecast elements ===")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "about.html")
    page.wait_for_selector("body[data-ready=true]")

    def labels():
        return page.eval_on_selector_all(".signal", "els => els.map(e => e.textContent.trim().replace(/\\s+/g, ' '))")

    good = lambda ts: len(ts) >= 1 and all(re.fullmatch(r"[●▲■] (Green|Amber|Red)", t) for t in ts)
    sig = labels()
    check(good(sig) and len(sig) == 1, f"Methods: the score's colour shows its text label and icon {sig}")
    check(page.locator(".score-value").inner_text().strip() != "", "Methods: score value shown")
    check("As of" in page.locator(".score-panel .score-asof").inner_text(), "Methods: score panel has its 'As of' line")
    check(page.locator(".drivers li").count() == 3, f"Methods: 3 drivers listed ({page.locator('.drivers li').count()})")
    head = page.locator("#head-title").inner_text()
    check("Experimental" in head, f"Methods: the score is labelled experimental ({head!r})")
    test = page.locator("#recession-test")
    check(test.count() == 1 and test.is_visible() and test.locator("tbody tr").count() == 2,
          "Methods: the recession test is shown beside the score, 2 rows")

    # Review WP2: what the score is, and is not
    panel_text = page.locator(".score-panel").inner_text()
    for words in ["stress alert, not a recession forecast", "claim frequency", "claim severity",
                  "chance of a claims jump or unemployment rise in the next 6 months"]:
        check(words in panel_text, f"Methods: score panel says '{words}'")
    check(page.locator(".score-panel .why a[href='duration.html']").count() == 1, "Methods: score definition links to Duration")
    check("new deterioration" not in (SITE / "about.html").read_text(encoding="utf-8"), "Methods: no 'new deterioration' in about.html")
    check("Backtest" not in panel_text, "Methods: score chart says 'Tested on history', not 'Backtest'")
    text = page.inner_text("main")
    check(not re.search(r"\b(nan|NaN|None|undefined)\b", text), "Methods: no 'nan' / 'None' in the page text")

    page.goto(base + "recession.html?range=5y")
    page.wait_for_selector("body[data-ready=true]")
    pdata = json.loads(page.locator("#page-data").text_content())
    ur_spec = next(s for s in pdata["charts"] if s["id"] == "unemployment-rate")

    def ur_state():
        return next(c for c in page.evaluate(TODAY_JS) if c["id"] == "chart-unemployment-rate")

    st = ur_state()
    check(len(st["today"]) >= 4 and all(v is True for v in st["today"]),
          f"5Y: fan, middle line and FOMC marker shown ({len(st['today'])} elements)")
    check(st["whatif"] and all(v is False for v in st["whatif"]), "5Y: what-if paths hidden until the box is ticked")
    # Review WP3: two FOMC markers, middle line to 6 months only (3 points), no nowcast, bands = live_latest.json
    traces = page.evaluate("""() => document.getElementById('chart-unemployment-rate').data.map(t => ({
        name: t.name || '', n: (t.x || []).length, y: t.y}))""")
    live_ur = json.loads((ROOT / "data" / "model" / "live_latest.json").read_text(encoding="utf-8"))
    fomc_names = [t["name"] for t in traces if t["name"].startswith("FOMC median")]
    check(len(fomc_names) == 2, f"Recession & Fed: 2 FOMC markers, this year's and next year's Q4 {fomc_names}")
    mid = [t for t in traces if t["name"] == "Forecast: middle line"]
    check(len(mid) == 1 and mid[0]["n"] == 3, f"Recession & Fed: middle line has 3 points (today, 3 and 6 months) {[t['n'] for t in mid]}")
    check(not any(t["name"].startswith("Nowcast") for t in traces), "Recession & Fed: no nowcast on the unemployment chart")
    fan = live_ur["fans"]["ur"]
    want_80 = [round(v, 6) for v in [fan["level"]] + [h["q10"] for h in fan["horizons"]]]
    got_80 = [[round(v, 6) for v in t["y"]] for t in traces if t["name"] == "Forecast: 80% band"]
    check(got_80 == [want_80], f"Recession & Fed: 80% band lower edge = live_latest.json fans ({got_80} vs {want_80})")
    ur_notes = " ".join(page.locator("#card-unemployment-rate .chart-note").all_inner_texts())
    check("Q4 2027" in ur_notes and "Nowcast" not in ur_notes and "nowcast" not in ur_notes,
          f"Recession & Fed: unemployment notes name Q4 2027 and no nowcast ({ur_notes[:120]!r})")
    # The Forecasts table says "held 50% and 80% of outcomes in testing", which is right there, so only the chart card is read
    for name, text in (("recession.html", page.locator("#card-unemployment-rate").text_content()),
                       ("duration.html", (SITE / "duration.html").read_text(encoding="utf-8"))):
        check("50% and 80% of outcomes" not in text,
              f"{name}: fan footer gives coverage as measured (no '50% and 80% of outcomes')")
    check(st["x"][1] == ur_spec["ahead"], f"5Y: unemployment chart runs on to the forecast end {ur_spec['ahead']} (got {st['x'][1]})")
    for key in ["2008-09", "2001", "2020"]:
        page.click(f".timecontrol > button[data-range='{key}']")
        page.wait_for_timeout(300)
        st = ur_state()
        check(all(v is False for v in st["today"] + st["whatif"]), f"{key}: forecast elements hidden (history only)")
    page.click(".timecontrol > button[data-range='custom']")
    page.fill("#tc-custom input[name=from]", "2015-01-01")
    page.fill("#tc-custom input[name=to]", "2019-12-31")
    page.click("#tc-custom button[type=submit]")
    page.wait_for_timeout(300)
    check(all(v is False for v in ur_state()["today"]), "custom 2015-2019: forecast elements hidden")
    page.click(".timecontrol > button[data-range='1y']")
    page.wait_for_timeout(300)
    check(all(v is True for v in ur_state()["today"]), "1Y: forecast elements back")
    page.check("input[data-whatif='unemployment-rate']")
    page.wait_for_timeout(300)
    st = ur_state()
    check(st["whatif"] and all(v is True for v in st["whatif"]), "what-if box ticked: both what-if paths shown")
    check(st["x"][1] == ur_spec["whatif_ahead"], f"what-if shown: x-axis runs to {ur_spec['whatif_ahead']} (got {st['x'][1]})")
    page.screenshot(path=str(SHOTS / "recession_whatif.png"), full_page=False,
                    clip={"x": 0, "y": page.locator("#card-unemployment-rate").bounding_box()["y"], "width": 1280, "height": 620})
    page.click(".timecontrol > button[data-range='2008-09']")
    page.wait_for_timeout(300)
    check(all(v is False for v in ur_state()["whatif"]), "2008-09 with the box ticked: what-if paths still hidden")
    page.uncheck("input[data-whatif='unemployment-rate']")
    page.click(".timecontrol > button[data-range='5y']")
    page.wait_for_timeout(300)
    check(all(v is False for v in ur_state()["whatif"]), "box unticked: what-if paths hidden again")
    text = page.inner_text("main")
    check(not re.search(r"\b(nan|NaN|None|undefined)\b", text), "Recession & Fed: no 'nan' / 'None' in the page text")
    page.goto(base + "recession.html")
    page.wait_for_selector("body[data-ready=true]")
    sig = labels()
    check(good(sig) and len(sig) >= 7, f"Recession & Fed: {len(sig)} colours, each with its text label and icon")
    panel = page.locator("#trt-title ~ .table-scroll tbody tr:not(.muted)").count()
    context = page.locator("#trt-title ~ .table-scroll tbody tr.muted").count()
    check(panel == 5 and context == 2, f"Recession & Fed: 5 panel triggers and 2 context rows ({panel}, {context})")
    # text_content also reads the closed boxes (inner_text skips hidden text)
    full = " ".join(page.locator("main").text_content().split())
    for words in ["long lead, often 12+ months", "real-time history only since 2011", "lower confidence",
                  "shown for context", "Confirmation status:",
                  "Has deterioration already begun?", "Red on the Sahm indicator or new claims",
                  "weakest when it mattered most"]:            # the last one: review WP3, forecast-range wording
        check(words in full, f"Recession & Fed: says '{words}'")
    check(not re.search(r"\b(nan|NaN|None|undefined)\b", full), "Recession & Fed: no 'nan' / 'None' in the page text")
    check(page.locator("#tr-title").text_content().strip() == "Confirmation triggers", "Recession & Fed: heading 'Confirmation triggers'")
    check(not re.search(r"Layer 1|[Ww]arning triggers|trigger 1 or 2", full), "Recession & Fed: no 'Layer 1' / 'warning triggers' wording")
    fc_rows = [" ".join(r.split()) for r in page.locator("#fc-title ~ .table-scroll tbody tr").all_inner_texts()]
    check(any("nowcast" in r and "9 times in 10" in r for r in fc_rows), "Recession & Fed: forecast table has the nowcast row")
    check(any("12 months" in r and "FOMC Q4 2027" in r for r in fc_rows), "Recession & Fed: 12-month row benchmarks FOMC Q4 2027")
    import csv
    # Review WP8 T1: the chance of a 0.5 pt rise only at the unemployment-rate horizons that passed the test, in words
    with open(ROOT / "data" / "model" / "forecast_tail_reliability.csv", encoding="utf-8") as f:
        tail_ok = {int(r["horizon"]): float(r["observed"]) for r in csv.DictReader(f)
                   if r["target"] == "ur" and r["bin"] == "base_rate" and r["show"] == "True"}
    heads = [h.strip() for h in page.locator("#fc-title ~ .table-scroll thead th").all_inner_texts()]
    check(("Chance of a rise of 0.5 pt or more" in heads) == bool(tail_ok),
          f"Recession & Fed: tail-chance column present only if a horizon passed T1 ({sorted(tail_ok)})")
    phrases = ("under 1 in 10", "about 1 in 8", "about 1 in 4", "about 1 in 3 to 1 in 2", "above 50%")
    for hz in (3, 6, 12):
        row = next((r for r in fc_rows if r.startswith(f"{hz} months")), "")
        has = any(p in row for p in phrases) and "usual:" in row
        check(has == (hz in tail_ok) and (hz not in tail_ok or f"usual: {tail_ok[hz] * 100:.0f}%" in row),
              f"Recession & Fed: {hz}-month row {'shows' if hz in tail_ok else 'has no'} tail chance ({row[:120]!r})")
    page.goto(base + "about.html")
    page.wait_for_selector("body[data-ready=true]")
    body = page.inner_text("main")
    full = " ".join(page.locator("main").text_content().split())
    for words in ["Tested on history (not live forecasts)", "44% on claims as first published", "about 1 red month in 5",
                  "does not measure the duration of unemployment"]:
        check(words in full, f"Methods: says '{words}'")
    # 8 boxes: "What the forecast ranges can and can't do" is beside the ranges (Recession & Fed) since redesign stage 6
    check(page.locator(".method details").count() >= 8, f"Methods: {page.locator('.method details').count()} methodology sections")
    check(not re.search(r"\b(nan|NaN|None|undefined)\b", body), "Methods: no 'nan' / 'None' in the page text")
    # Review WP2: one headline colour badge, the confirmation-trigger heading, the event table's new column
    head_badges = page.locator(".outlook-head .signal").count()     # the score panel
    check(head_badges == 1, f"Methods: exactly one colour badge in the header section ({head_badges})")
    check(not re.search(r"Layer 1|[Ww]arning triggers|trigger 1 or 2", body), "Methods: no 'Layer 1' / 'warning triggers' wording")
    ev = page.locator("#track table:not(#hit-rates)").first   # WP1: the hit-rate table comes first
    heads = [h.strip() for h in ev.locator("thead th").all_inner_texts()]
    rises = [t.strip() for t in ev.locator("tbody tr td:nth-child(4)").all_inner_texts()]
    check("Unemployment rise" in heads and len(rises) == 7, f"Methods: event table has 'Unemployment rise' for 7 events {rises}")
    check(rises == ["+2.2 pt", "+0.5 pt", "+0.1 pt", "+5.6 pt", "+11.3 pt", "+0.5 pt", "+0.9 pt"],
          f"Methods: unemployment rises match events.csv (#9-#15) {rises}")
    # Review WP1: the track record states the range, the first-published figure and the long 2022-2025 run, and the
    # hit-rate table (3 rows) matches data/model/score_skill_summary.csv
    track = " ".join(page.locator("#track").text_content().split())
    method = " ".join(page.locator(".method").first.text_content().split())     # closed <details> included
    for words in ["90% range", "as first published", "Episode counts understate long warnings"]:
        check(words in track, f"Methods track record: says '{words}'")
    for words in ["38 months in a row", "so those results lean favourable"]:
        check(words in method, f"Methods methodology: says '{words}'")
    check(page.locator("details#stretch-2022-2025").count() == 1, "Methods: the 2022–2025 note has its anchor")
    # Review WP3: forecast-range wording, the split coverage columns, the nowcast row in the forecast table
    # Review WP4 Part D: the forecast tests now date events in real time, so WP3's live-dating Limits item is gone
    check("live ranges will react more slowly than the tests suggest" not in method,
          "Methods Limits: no live-dating item (forecast tests use real-time event dating since WP4)")
    fan_heads = [h.strip() for h in page.locator("#track table").last.locator("thead th").all_inner_texts()]
    check("80%, before an event" in fan_heads and "80%, during an event" in fan_heads
          and "80%, around events" not in fan_heads, f"Methods: backtest table splits coverage {fan_heads}")
    import csv
    with open(ROOT / "data" / "model" / "score_skill_summary.csv", encoding="utf-8") as f:
        rv = next(r for r in csv.DictReader(f) if r["basis"] == "revised")
    cells = [[c.strip() for c in r] for r in page.eval_on_selector_all(
        "#hit-rates tbody tr", "rows => rows.map(r => [...r.cells].map(c => c.innerText))")]
    want = [[str(int(rv[f"n_{k}"])), f"{float(rv[f'hit_{k}']) * 100:.0f}%"] for k in ("red", "amber", "green")]
    check(len(cells) == 3 and [c[1:] for c in cells] == want,
          f"Methods: hit-rate table has 3 rows matching score_skill_summary.csv ({[c[1:] for c in cells]} vs {want})")
    live = json.loads((ROOT / "data" / "model" / "live_latest.json").read_text(encoding="utf-8"))
    change = page.locator(".score-change").inner_text()
    # Review WP9 C2: a first live run says only "First live run" (no arrow, no number); otherwise the line names
    # what it compares with. A delayed-claims suffix (" · provisional ...") may follow either.
    if live["score"].get("first_live_run"):
        ok = change.split(" · ")[0] == "First live run" and not re.search(r"[▲▼]|\d", change.split(" · ")[0])
    else:
        ok = "vs." in change or change == "no new claims data"
    check(ok and "backtest" not in change, f"Methods: the change line says what it compares with ({change!r})")
    # Review WP9 C5: the two rate tiles show the 4-week average, as in the latest row of the DOL rates file
    import csv
    with open(ROOT / "data" / "processed" / "dol" / "claims_rates_weekly.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    est_file = ROOT / "data" / "processed" / "dol" / "claims_estimates.csv"
    estimates_on = est_file.exists() and len(est_file.read_text(encoding="utf-8").strip().splitlines()) > 1
    for where, title, col, scale, unit in [
            ("job-losses.html", "New claims rate, 4-week average", "ic_rate_sa_4wk", 100, " per 10k"),
            ("duration.html", "Continuing claims rate, 4-week average", "cc_rate_sa_4wk", 1, "%")]:
        page.goto(base + where)
        page.wait_for_selector("body[data-ready=true]")
        tiles = {t.locator("h3").inner_text().strip(): t for t in page.locator(".tile").all()}
        if title not in tiles:
            check(False, f"{where}: tile '{title}' present ({list(tiles)})")
            continue
        got = tiles[title].locator(".tile-value").inner_text().strip()
        pct = tiles[title].locator(".tile-pct").inner_text().strip()
        if estimates_on:
            print(f"  (skipped value check for '{title}': estimated claims weeks are on file)")
        else:
            want = f"{float([r for r in rows if r[col]][-1][col]) * scale:.1f}{unit}"
            check(got == want, f"{where}: '{title}' tile = latest {col} in the DOL file ({got} vs {want})")
        check(pct.endswith("(rates before 1978 are not strictly comparable)"),
              f"{where}: '{title}' percentile line carries the 1978 note ({pct!r})")

    # ---- Stage 3e-2: claims pages ----
    for href, cid, has_fan in [("job-losses.html", "ic-rate", False), ("duration.html", "cc-rate", True)]:
        page.goto(base + href)
        page.wait_for_selector("body[data-ready=true]")
        spec = next(s for s in json.loads(page.locator("#page-data").text_content())["charts"] if s["id"] == cid)

        def st():
            return next(c for c in page.evaluate(TODAY_JS) if c["id"] == f"chart-{cid}")

        s0 = st()
        if has_fan:
            check(len(s0["today"]) >= 4 and all(v is True for v in s0["today"]), f"{href}: fan shown in 5Y")
            check(s0["x"][1] == spec["ahead"], f"{href}: chart runs on to the fan's end {spec['ahead']} (got {s0['x'][1]})")
        else:
            check(len(s0["today"]) == 0, f"{href}: no forecast fan on the initial-claims chart")
            check(s0["x"][1] == TODAY_OF(page), f"{href}: chart ends today while the what-if box is off (got {s0['x'][1]})")
        check(s0["whatif"] and all(v is False for v in s0["whatif"]), f"{href}: what-if paths hidden until ticked")
        page.check(f"input[data-whatif='{cid}']")
        page.wait_for_timeout(300)
        s1 = st()
        check(all(v is True for v in s1["whatif"]) and s1["x"][1] == spec["whatif_ahead"],
              f"{href}: what-if ticked shows both paths to {spec['whatif_ahead']} (got {s1['x'][1]})")
        page.click(".timecontrol > button[data-range='2008-09']")
        page.wait_for_timeout(300)
        s2 = st()
        check(all(v is False for v in s2["today"] + s2["whatif"]), f"{href}: 2008-09 view shows history only")
        notes = page.locator(f"#card-{cid} .chart-note").all_inner_texts()
        want = "52-week ranges are not shown" if has_fan else "We don't show a forecast range for initial claims"
        check(any(want in n for n in notes), f"{href}: note '{want}…' present")
        if not has_fan:
            check(any("In the early-warning score, new claims" in n for n in notes), f"{href}: score driver line present")
        check(not re.search(r"\b(nan|NaN|None|undefined)\b", page.inner_text("main")), f"{href}: no 'nan' / 'None'")

    # ---- Leading: signal colours and context labels ----
    page.goto(base + "recession.html#indicators")
    page.wait_for_selector("body[data-ready=true]")
    cells = page.eval_on_selector_all(".summary tbody tr", """rows => rows.map(r => ({
        name: r.cells[0].innerText.split('\\n')[0], signal: r.querySelector('.signal-cell').innerText.replace(/\\s+/g, ' ')}))""")
    by = lambda word: [c for c in cells if word.lower() in c["name"].lower()]
    yc, nf = by("Yield curve"), by("National Financial Conditions")
    check(len(yc) == 1 and re.match(r"[●▲■] (Green|Amber|Red)", yc[0]["signal"]) and "long lead" in yc[0]["signal"],
          f"Leading: yield curve has its colour and 'long lead' note {yc}")
    check(len(nf) == 1 and re.match(r"[●▲■] (Green|Amber|Red)", nf[0]["signal"]) and "since 2011" in nf[0]["signal"],
          f"Leading: NFCI has its colour and 'real-time only since 2011' note {nf}")
    ctx = [c for c in cells if "Shown for context" in c["signal"]]
    check(len(ctx) == 3 and not any(re.search(r"Green|Amber|Red", c["signal"]) for c in ctx),
          f"Leading: temp help and the two factory surveys are context, with no colour ({len(ctx)} rows)")
    th = next((c for c in ctx if "Temporary-help" in c["signal"]), None)
    th_live = next(c for c in live["score"]["contributions"] if c["input"] == "temp_help")
    check(th is not None and th_live["sentence"] in th["signal"],
          f"Leading: temp help uses the score driver's wording ({th_live['sentence']!r})")

    # ---- Data for Analysts: model files ----
    from openpyxl import load_workbook
    page.goto(base + "data.html")
    links = page.eval_on_selector_all("#model a[download]", "els => els.map(e => e.getAttribute('href'))")
    check(len(links) == 10, f"Data: 5 model files as CSV and XLSX ({len(links)} links)")
    bad = []
    for href in [l for l in links if l.endswith(".xlsx")]:
        wb = load_workbook(SITE / href, read_only=True)
        about = [r for r in wb["About"].iter_rows(values_only=True)]
        if wb.sheetnames != ["Data", "About"] or not any("not official statistics" in str(r) for r in about):
            bad.append(href)
    check(not bad, f"Data: every model XLSX has an About sheet saying 'not official statistics' {bad}")
    check("UNRATEMD" in page.locator("#model").inner_text() and not any("UNRATEMD" in l for l in links),
          "Data: FOMC median named as a FRED reference, not offered as a file")
    page.goto(base + "about.html")
    check(page.locator("#updates a[href='#methodology']").count() == 1, "Methods: Updates links to the methodology")
    about = page.inner_text("main")
    check("No forecast yet" not in about and page.locator("#methods a[href='recession.html#forecast-ranges']").count() == 1,
          "Methods: no 'No forecast yet'; points to the forecast ranges")
    check("manual" in about, "Methods: says which model steps are manual")
    # Review X5: the Model card section, its table read from score_skill_summary.csv, and its contents link
    import pandas as pd
    summ = pd.read_csv(ROOT / "data" / "model" / "score_skill_summary.csv").set_index("basis")
    card_rows = page.locator("#card-table tbody tr")
    red_cells = [card_rows.nth(0).locator("td").nth(i).inner_text() for i in (1, 2)] if card_rows.count() else []
    want_red = [f"{int(summ.loc[b, 'n_red'])} months, {summ.loc[b, 'hit_red'] * 100:.0f}% followed by an event"
                for b in ("first_published", "revised")]
    check(page.locator("nav.toc a[href='#model-card']").count() == 1 and card_rows.count() == 4
          and red_cells == want_red, f"Methods: Model card with 4 rows; red row {red_cells} = {want_red}")
    check("not a recession forecast" in page.locator("#model-card").inner_text(),
          "Methods: Model card says 'not a recession forecast'")
    check(not errors, f"no browser errors {errors[:3] if errors else ''}")
    page.context.close()


# ===========================================================================
# States page (Phase 4 stage 4b)
# ===========================================================================
def expected_snapshot(end: str) -> dict:
    """What the page should show for a time-setting end date, worked out here from site/assets/states.json the way
    states.js does: the last week (month) at or before the end in which at least 90% of the areas report."""
    import math
    P = json.loads((SITE / "assets" / "states.json").read_text(encoding="utf-8"))

    def last(arrays, keys, key):
        carriers = sum(any(v is not None for v in a) for a in arrays)
        need = math.ceil(0.9 * carriers)
        i = max((k for k, x in enumerate(keys) if x <= key), default=-1)
        while i >= 0 and sum(a[i] is not None for a in arrays) < need:
            i -= 1
        return i

    return {"P": P, "ic": last(P["w"]["icy"], P["weeks"], end), "cc": last(P["w"]["cc"], P["weeks"], end),
            "exh": last(P["m"]["exh"], P["months"], end[:7])}


def fmt_long(d: str) -> str:
    """2026-10-31 -> 'Oct 31, 2026' (the site's date format)."""
    y, m, dd = d.split("-")
    return f"{['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][int(m) - 1]} {int(dd)}, {y}"


def signed(v: float, dec: int, unit: str) -> str:
    r = round(v, dec)
    return ("+" if r > 0 else "\u2212" if r < 0 else "") + f"{abs(r):,.{dec}f}{unit}"


def table_column(page, i: int) -> list:
    return page.evaluate(f"() => [...document.querySelectorAll('#state-table tbody tr')].map(r => r.cells[{i}].textContent)")


def as_numbers(vals: list) -> list:
    """Table cells as numbers. Drops an older reading's own date, e.g. '+4.7% (Nov 14)', and skips cells with no value."""
    nums = [v.split(" (")[0] for v in vals if v not in ("—", "not reported", "n/a")]
    return [float(v.replace("\u2212", "-").replace("+", "").replace("%", "").replace(",", "")) for v in nums]


def check_states(browser, base) -> None:
    """Map, tiles and table follow the END of the time setting; the National / Weighted switch; sorting; the
    wording rule (no 'footprint' or 'employer', no exact weights, state counts only in [data-count] elements)."""
    import re
    import pandas as pd

    print("\n=== States page (map, tiles, table, views) ===")
    url = base + "states.html"
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(url)
    page.wait_for_selector("body[data-ready=true][data-states-ready=true]", timeout=30000)
    today = TODAY_OF(page)
    snap = expected_snapshot(today)
    P = snap["P"]
    week = P["weeks"][snap["ic"]]

    n_paths = page.locator("#states-map .choroplethlocation").count()
    check(n_paths == 51, f"map draws the states and DC ({n_paths} shapes)")
    asof = page.locator("#states-asof").text_content()
    check(fmt_long(week) in asof, f"'as of' line shows the latest complete week {fmt_long(week)}: {asof}")

    # Tile 1 by hand: the national year-on-year change in the data file for that week
    ww = pd.read_csv(ROOT / "data" / "processed" / "states" / "weighted_weekly.csv").set_index("week_ended")
    want = "National " + signed(ww.national_ic_yoy_pct[week], 1, "%")
    got = page.locator("#tile-icy [data-fill=value]").text_content()
    check(got == want, f"new-claims tile = data file ({got} vs {want})")
    # Table by hand: Texas 4-week average new claims and its continuing claims rate
    sw = pd.read_csv(ROOT / "data" / "processed" / "states" / "state_weekly.csv").set_index(["state", "week_ended"])
    tx = page.evaluate("""() => [...document.querySelectorAll('#state-table tbody tr')]
        .map(r => [...r.cells].map(c => c.textContent)).filter(c => c[0] === 'Texas')[0]""")
    want_ic = f"{sw.initial_claims_4wk[('TX', week)]:,.0f}"
    want_cc = f"{sw.cc_rate_4wk[('TX', P['weeks'][snap['cc']])]:.2f}%"
    check(tx[1] == want_ic and tx[5] == want_cc, f"Texas row = data file ({tx[1]}, {tx[5]} vs {want_ic}, {want_cc})")
    want_n = signed(sw.ic_vs_normal_pct[('TX', week)], 0, "%")
    check(tx[3] == want_n, f"Texas 'vs. normal' = data file ({tx[3]} vs {want_n})")
    cells = page.evaluate("""() => [...document.querySelectorAll('#state-table tbody td.num')].map(c => c.textContent)""")
    odd = [c for c in cells if not re.match(r"^(not reported|n/a|[−+]?[\d,.]+( pt|%)?( \(.+\))?)$", c)]
    check(not odd, f"every table value is a number (with its own date if older), 'not reported' or 'n/a' {odd[:3]}")
    n_spark = page.locator("#state-table svg.spark").count()
    check(n_spark >= 50, f"table sparklines drawn ({n_spark})")
    n_rows = page.locator("#state-table tbody tr").count()
    check(n_rows == len(P["areas"]), f"table has every area ({n_rows} rows)")
    texts = page.locator("main").inner_text()
    check(not re.search(r"\b(nan|NaN|undefined|null|None)\b", texts), "no blank-value words on the page")

    print("Sorting")
    page.click("#state-table th button[data-sort=icy]")
    nums = as_numbers(table_column(page, 2))
    check(nums == sorted(nums, reverse=True), f"sort by 'vs. yr ago': highest first ({nums[:3]})")
    page.click("#state-table th button[data-sort=icy]")
    nums = as_numbers(table_column(page, 2))
    check(nums == sorted(nums), "second click reverses it")
    check(page.locator("#state-table th[aria-sort=ascending] button[data-sort=icy]").count() == 1, "aria-sort set")

    print("Map measures")
    for m in P["measures"]:
        page.check(f"input[name=measure][value={m['key']}]")
        page.wait_for_timeout(250)
        footer = page.locator("#map-footer").text_content()
        n = page.locator("#states-map .choroplethlocation").count()
        check(footer.startswith(m["label"]) and n >= 51, f"measure '{m['label']}': map redrawn ({n} shapes)")
    page.check("input[name=measure][value=icy]")

    print("Time setting: the map, tiles and table follow its end")
    page.click(".timecontrol > button[data-range='2008-09']")
    page.wait_for_timeout(500)
    s08 = expected_snapshot("2011-12-31")
    w08 = fmt_long(P["weeks"][s08["ic"]])
    check(w08 in page.locator("#states-asof").text_content(), f"2008-09 view: tiles and map as of {w08}")
    dated = page.evaluate("() => document.querySelectorAll('#state-table .cell-date').length")
    check(w08 in page.locator("#table-asof").text_content() and dated < 40,
          f"2008-09 view: table as of {w08}; {dated} values carry an older date of their own")
    page.click(".timecontrol > button[data-range='5y']")
    page.wait_for_timeout(500)
    check(fmt_long(week) in page.locator("#states-asof").text_content(), "back to 5Y: latest week again")

    print("National / Weighted view")
    view_traces = "document.getElementById('chart-diffusion').data.filter(t => t.meta && t.meta.view).map(t => t.visible)"
    hidden = page.evaluate("[...document.querySelectorAll('[data-view-only=weighted]')].every(e => e.hidden)")
    dashed = page.evaluate(view_traces)
    check(hidden and dashed == [False], f"National view: weighted parts hidden, dashed line off ({dashed})")
    map_z = page.evaluate("document.getElementById('states-map').data[0].z")
    page.click("[data-view=weighted]")
    page.wait_for_timeout(600)
    shown = page.evaluate("[...document.querySelectorAll('[data-view-only=weighted]')].every(e => !e.hidden)")
    dashed = page.evaluate(view_traces)
    widths = page.evaluate("[...document.querySelectorAll('.weighted-section .chart')]"
                           ".map(e => Math.round(e.getBoundingClientRect().width))")
    check(shown and dashed == [True] and "view=weighted" in page.url,
          "Weighted view: parts shown, dashed line on, address ?view=weighted")
    check(all(w > 400 for w in widths), f"weighted charts drawn at full width ({widths})")
    n_dl = page.locator(".weighted-section [data-csv-menu]").count()
    check(n_dl == 4, f"weighted charts offer CSV downloads ({n_dl} of 4)")
    contrib = page.locator("#contrib-body tr").count()
    check(page.locator("#contributors").is_visible() and contrib >= 1, f"top-contributors table shown ({contrib} rows)")
    check(page.evaluate("document.getElementById('states-map').data[0].z") == map_z, "the map is the same in both views")
    page.goto(url + "?view=weighted&range=2020")
    page.wait_for_selector("body[data-ready=true][data-states-ready=true]")
    check(page.evaluate("[...document.querySelectorAll('.weighted-section')].every(e => !e.hidden)"),
          "shared link ?view=weighted opens the Weighted view")

    print("Review Gates 2-3: notes, lists, drill-down")
    import datetime as _dt
    ago = _dt.date.fromisoformat(week) - _dt.timedelta(days=364)
    want_note = (ago - _dt.timedelta(days=21)).isoformat() <= P["shutdownWeeks"][1] and ago.isoformat() >= P["shutdownWeeks"][0]
    page.goto(url)
    page.wait_for_selector("body[data-ready=true][data-states-ready=true]")
    check(page.locator("#shutdown-note").is_visible() == want_note, f"2025-shutdown note shown = {want_note}")
    check("context, not tested" in page.locator("#rising").inner_text(), "rising-states list labelled 'context, not tested'")
    check(page.locator("#rising .signal").count() == 0, "rising-states list has no red / amber / green")
    page.select_option("#drill-state", "OH")
    page.wait_for_timeout(500)
    n_drill = page.evaluate("() => [...document.querySelectorAll('.drill-chart')].filter(d => d.data && d.data.length).length")
    check("Ohio" in page.locator("#drill-title").inner_text() and n_drill == 5, f"drill-down: Ohio, {n_drill} of 5 charts")
    page.click("#state-table tbody tr:nth-child(3)")
    page.wait_for_timeout(500)
    first3 = table_column(page, 0)[2]
    check(first3 in page.locator("#drill-title").inner_text(), f"table row click opens the drill-down ({first3})")

    print("Wording (O1)")
    visible = page.evaluate("""() => { const c = document.querySelector('main').cloneNode(true);
        c.querySelectorAll('[data-count]').forEach(e => e.remove()); return c.innerText; }""")
    html = (SITE / "states.html").read_text(encoding="utf-8")
    payload = (SITE / "assets" / "states.json").read_text(encoding="utf-8")
    bad = [w for w in ("footprint", "employer", "branch") if re.search(w, visible + html, re.I)]
    check(not bad, f"States page never says {bad or 'footprint / employer / branch'}")
    counts = re.findall(r"\b\d+\s+states\b", visible, re.I)
    check(not counts, f"state counts only in the marked tile elements {counts[:3]}")
    weights = pd.read_csv(ROOT / "config" / "state_weights.csv", comment="#")
    leaked = [f"{w:.6f}" for w in weights.weight if f"{w:.6f}" in html or f"{w:.6f}" in payload]
    check(not leaked and '"weights"' not in payload and "rank" not in payload,
          f"no exact weight, weight list or rank in the page or its data file ({leaked[:2]})")

    print("Dark mode and phone")
    page.click("#theme-toggle")
    page.wait_for_timeout(500)
    bg = page.evaluate("document.getElementById('states-map').layout.paper_bgcolor")
    check(bg == "#1a1a19", f"dark mode: map redrawn dark ({bg})")
    page.screenshot(path=str(SHOTS / "states_weighted_dark.png"), full_page=True)
    page.click("#theme-toggle")
    pp = browser.new_context(viewport={"width": 400, "height": 860}, device_scale_factor=2,
                             is_mobile=True, has_touch=True).new_page()
    pp.goto(url)
    pp.wait_for_selector("body[data-states-ready=true]")
    right = pp.evaluate("Math.round(document.getElementById('states-map').getBoundingClientRect().right)")
    check(right <= 400, f"phone: map fits the screen (right edge {right} px)")
    check(not errors, f"no browser errors {errors[:3] if errors else ''}")
    page.context.close(); pp.context.close()


# ===========================================================================
# Shutdown fallback labels (Phase 4 stage 4c)
# ===========================================================================
def check_estimates(browser, base) -> None:
    """Normal build: no estimate wording anywhere. Build with estimated weeks (a real delay, or the PC preview
    UW_PREVIEW_DELAY=N): the freshness line, chart legends and hollow markers, the 'provisional' score note, the
    'What changed' sentences and the About method note all say so."""
    import re

    print("\n=== Shutdown fallback labels ===")
    pages = {p.name: p.read_text(encoding="utf-8") for p in SITE.glob("*.html")}
    active = "estimate (release delayed)" in pages["job-losses.html"].lower()
    check(bool(re.search(r"estimates\s+national claims from the state filings", pages["about.html"])),
          "Methods explains the fallback and its tested error")
    if not active:
        hits = [n for n, h in pages.items() if re.search(r"estimated from state filings ·|Estimate \(release delayed\)|"
                                                         r"Provisional: the score", h)]
        check(not hits, f"normal build: no estimate labels on any page {hits}")
        return
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(base + "index.html")
    page.wait_for_selector("body[data-ready=true]")
    fresh = page.locator(".freshness").inner_text()
    check("(last published)" in fresh and "estimated from state filings" in fresh, f"freshness line: {fresh[:160]}")
    check("estimated from state filings" in page.locator("main > .model-note").first.inner_text(), "Summary: note on the estimated claims")
    week = page.locator(".sum-tile").first.locator(".sum-asof").inner_text()
    check(week.endswith(", estimated"), f"Summary: the Job losses tile marks its week as estimated ({week})")
    page.goto(base + "recession.html")
    page.wait_for_selector("body[data-ready=true]")
    note = " ".join(page.locator("main > .model-note").all_inner_texts())
    check("Provisional" in note, f"Recession & Fed: the forecasts say provisional: {note[:120]}")
    page.goto(base + "about.html")
    page.wait_for_selector("body[data-ready=true]")
    note = page.locator(".score-panel .model-note").inner_text() if page.locator(".score-panel .model-note").count() else ""
    check("Provisional" in note, f"score panel says provisional: {note[:120]}")
    page.goto(base + "job-losses.html")
    page.wait_for_selector("body[data-ready=true]")
    changes = page.locator(".changes").inner_text()
    check("estimated from state filings" in changes, "'What changed' marks estimated weeks")
    legends = page.evaluate("""() => [...document.querySelectorAll('.chart')].flatMap(gd => gd.data
        .filter(t => t.marker && t.marker.symbol === 'circle-open').map(t => t.name))""")
    check(any("estimate" in n.lower() for n in legends), f"hollow-marker traces labelled as estimates {legends[:3]}")
    page.context.close()


def wp7_expected() -> dict:
    """Review WP7: the panel's warning levels, worked out here independently from the FRED files and the live run
    (amber for new claims = 1.15 x the lowest 4-week average of the previous 52 weeks, nearest 500; continuing
    claims = 1.10 x the 4-week average 52 weeks earlier, in millions; Sahm = lowest 3-month average of the
    previous 12 months + 0.30)."""
    import pandas as pd
    live = json.loads((ROOT / "data" / "model" / "live_latest.json").read_text(encoding="utf-8"))
    i = live["inputs"]
    read = lambda s: pd.read_csv(ROOT / "data" / "processed" / f"{s}.csv", parse_dates=["date"]).set_index("date")["value"].dropna()
    ic4 = read("IC4WSA")
    ic4 = ic4[ic4.index <= i["initial_claims_week"]]
    cc4 = read("CCSA").rolling(4).mean()
    cc4 = cc4[cc4.index <= i["continuing_claims_week"]].dropna()
    ur3 = read("UNRATE")
    ur3 = ur3[ur3.index <= i["unemployment_month"]].rolling(3).mean().dropna()
    amber_ic = int(round(1.15 * ic4.iloc[-53:-1].min() / 500) * 500)
    amber_cc = 1.10 * cc4[cc4.index[-1] - pd.Timedelta(weeks=52)] / 1e6
    return {"claims": f"{amber_ic:,}", "cont": f"{amber_cc:.2f} million", "sahm": f"{ur3.iloc[-13:-1].min() + 0.30:.2f}%"}


def summary_expected() -> dict[str, str]:
    """The five tile figures, worked out here straight from the data files (not through summary.py)."""
    import pandas as pd
    raw = lambda n: pd.read_csv(ROOT / "data" / "processed" / f"{n}.csv")
    read = lambda n: raw(n)["value"].dropna()
    p = read("PAYEMS")
    avg = round((p.iloc[-1] - p.iloc[-4]) / 3) * 1000
    hires = read("JTSHIR").iloc[-3:].mean()
    gauges = [read("NYFED_RECPROB").iloc[-1] >= 30, raw("FED_EBP")["recession_prob_pct"].dropna().iloc[-1] >= 50,
              (read("RECPROUSM156N").iloc[-3:] > 80).all(), read("SAHMREALTIME").iloc[-1] >= 0.5]
    return {"Job losses": f"{read('IC4WSA').iloc[-1]:,.0f}",
            "Hiring": f"{hires:.1f}%" if avg >= 75_000 and hires < 3.5 else f"{'+' if avg > 0 else '−' if avg < 0 else ''}{abs(avg):,.0f}",
            "Time out of work": f"{read('UEMPMED').iloc[-1]:.1f} weeks", "Recession risk": f"{sum(gauges)} of 4",
            "Consumer credit": f"{read('DRCCLACBS').iloc[-1]:.1f}%"}


# Status words that may show on each tile, by icon (the icon and the word carry the status without the colour)
SUMMARY_WORDS = {
    "Job losses": {"●": ["Low", "Normal"], "▲": ["Rising", "High"], "■": ["Jumping"]},
    "Hiring": {"●": ["Solid"], "▲": ["Slow"], "■": ["Shrinking"]},
    "Time out of work": {"●": ["Steady", "Shortening", "Claims steady"], "▲": ["Lengthening", "Claims rising"],
                         "■": ["Lengthening fast", "Claims rising fast"]},
    "Recession risk": {"●": ["Quiet"], "■": ["Warning"]},
    "Consumer credit": {"●": ["Steady", "Improving"], "▲": ["Worsening", "High"], "■": ["Worsening fast"]}}
WORD_LIMIT = 250
# Everything the front page showed before redesign stage 4, and where it is now: (page, CSS selector, what it is)
MOVED = [
    ("about.html", ".score-panel .score-value", "early-warning score"),
    ("about.html", ".score-panel .drivers li", "what is moving the score"),
    ("about.html", "#chart-score-history", "score, last 2 years"),
    ("recession.html", "#warning-levels li", "distance to each warning level"),
    ("recession.html", "#card-unemployment-rate", "unemployment rate with forecast ranges"),
    ("recession.html", "input[data-whatif='unemployment-rate']", "what-if paths"),
    ("recession.html", "[data-csv-menu='unemployment-rate']", "unemployment rate download"),
    ("recession.html", ".number-tiles .tile", "unemployment rate tile"),
    ("job-losses.html", ".changes li", "what changed this week"),
    ("job-losses.html", ".number-tiles .tile", "new claims tiles"),
    ("job-losses.html", "#card-ic-rate", "initial claims rate chart"),
    ("duration.html", ".number-tiles .tile", "benefit tiles"),
    ("duration.html", "#card-cc-rate", "continuing claims rate chart"),
    ("about.html", "#updates", "release dates and updates"),
    # ... and everything the Outlook and Leading pages showed before redesign stage 6
    ("about.html", "#recession-test", "score tested on recessions"), ("about.html", "#three-things li", "three things to know"),
    ("about.html", "#colour-guide tbody tr", "how to use the colours"), ("about.html", "#horizons tbody tr", "other horizons"),
    ("about.html", "#chart-score-history-long", "score since 1980"), ("about.html", "[data-csv-menu='score-history-long']", "score download"),
    ("about.html", "#test-evidence", "what the test shows"), ("about.html", "#hit-rates tbody tr", "hit rates by colour"),
    ("about.html", "#forecast-accuracy tbody tr", "forecast accuracy"), ("about.html", "#episodes tbody tr", "every episode"),
    ("about.html", ".method details", "methodology"),
    ("recession.html", "#triggers", "confirmation triggers"), ("recession.html", "#trt-title", "trigger detail"),
    ("recession.html", "#fc-title", "forecasts table"), ("recession.html", "#ranges", "what the ranges can and can't do"),
    ("recession.html", ".summary tbody tr", "leading indicators table"),
    ("recession.html", "#card-yield-curve", "yield curve"), ("recession.html", "#card-financial-conditions", "financial conditions"),
    ("recession.html", "#card-bank-standards", "bank lending standards"),
    ("hiring.html", "#card-temp-help", "temporary help"), ("hiring.html", "#card-factory-hours", "factory hours"),
    ("hiring.html", "#card-part-time-economic", "involuntary part-time work"),
    ("economy.html", "#card-permits", "building permits"), ("economy.html", "#card-regional-surveys", "factory surveys"),
    ("economy.html", "#card-sentiment", "consumer sentiment"),
]


def visible_words(page) -> int:
    """Words a reader sees in the page body: everything with a letter or digit, the chart's axis labels included, before
    anything is opened. The menu, the 'Data through' line and the footer are the same on every page and not counted."""
    return sum(any(ch.isalnum() for ch in w) for w in page.locator("main").inner_text().split())


def check_summary(browser, base) -> None:
    """Redesign stage 4: the Summary page."""
    import re
    print("\n=== Summary page ===")
    want = summary_expected()
    for width, height in ((1280, 900), (400, 860)):
        page = browser.new_context(viewport={"width": width, "height": height}, is_mobile=width == 400,
                                   has_touch=width == 400).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(base)
        page.wait_for_selector("body[data-ready=true]")
        at = f"Summary, {width} px"
        words = visible_words(page)
        check(words <= WORD_LIMIT, f"{at}: at most {WORD_LIMIT} words before anything is opened ({words})")
        text = page.locator("main").inner_text()
        check(not re.search(r"\b(nan|NaN|None|undefined|not available)\b", text), f"{at}: no blank values in the text")
        check("score" not in text.lower() and "chance" not in text.lower(), f"{at}: no early-warning score, no chance of our own")
        sentence = page.locator("h1").inner_text()
        check(page.locator("h1").count() == 1 and sentence.endswith("."), f"{at}: opens with one sentence ({sentence})")
        tiles = page.locator(".sum-tile")
        names = [t.strip() for t in tiles.locator("h2").all_inner_texts()]
        check(names == list(SUMMARY_WORDS), f"{at}: five tiles in order {names}")
        for i, name in enumerate(names):
            t = tiles.nth(i)
            badge = " ".join(t.locator(".stand-badge").inner_text().split())
            icon, _, word = badge.partition(" ")
            neutral = word in ("No recent data", "One gauge on")
            check(icon and (neutral or word in SUMMARY_WORDS[name].get(icon, [])), f"{at}: {name} has an icon and a status word ({badge})")
            body = " ".join(t.inner_text().split())
            check(neutral or word.startswith("Claims") or want[name] in body, f"{at}: {name} shows {want[name]}, as in the data file")
            check(len(re.findall(r"(?:3|12) months: (?:better|worse|little changed)", body)) == 2, f"{at}: {name} gives its direction over 3 and 12 months")
            check(t.locator("svg polyline").count() == 1 and t.locator(".sum-asof").inner_text().strip() != "",
                  f"{at}: {name} has a trend line and the date of its figure")
            href = t.locator("a").get_attribute("href")
            target, _, anchor = href.partition("#")
            html = (SITE / (target or "index.html")).read_text(encoding="utf-8")
            check(not anchor or f'id="{anchor}"' in html, f"{at}: {name} links to something that exists ({href})")
        credit = tiles.nth(4).inner_text() if len(names) == 5 else ""
        check("months old" in credit, f"{at}: the credit tile says its figures are months old")
        n = [page.locator(f"#{i} li").count() for i in ("changes", "next")]
        check(n[0] == 3 and 1 <= n[1] <= 3, f"{at}: three lines of changes, 1 to 3 dates {n}")
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        right = page.evaluate("Math.max(...[...document.querySelectorAll('.card')].map(c => Math.round(c.getBoundingClientRect().right)))")
        check(overflow <= 0 and right <= width, f"{at}: nothing wider than the screen ({overflow} px, rightmost edge {right} px)")
        if width == 1280:
            bottom = max(tiles.nth(i).bounding_box()["y"] + tiles.nth(i).bounding_box()["height"] for i in range(len(names)))
            check(bottom <= height, f"{at}: the sentence and all five tiles are on the first screen (end at {bottom:.0f} px)")

        # The one chart and its switch
        pdata = json.loads(page.locator("#page-data").text_content())
        today, specs = pdata["today"], pdata["charts"]
        check(len(specs) == 1 and page.locator(".chart").count() == 1, f"{at}: one chart")
        rows = [r for r in specs[0]["table"]["rows"] if r[1] is not None]
        check(page.evaluate(STATE_JS)[0]["last"] == rows[-1][0], f"{at}: the chart ends with the last date in the data ({rows[-1][0]})")
        global TODAY
        TODAY = today
        starts = {"2y": years_before(today, 2), "10y": years_before(today, 10), "recessions": "2000-01-01"}
        shown = page.locator(".timecontrol > button").evaluate_all("els => els.map(e => e.dataset.range)")
        check(shown == list(starts), f"{at}: switch has 2 years, 10 years and past recessions {shown}")
        expect_window(page.evaluate(STATE_JS), specs, starts["2y"], today, f"{at}, first view")
        for key, start in list(starts.items())[::-1]:
            page.click(f".timecontrol > button[data-range='{key}']")
            page.wait_for_timeout(300)
            expect_window(page.evaluate(STATE_JS), specs, start, today, f"{at}, {key}")
            pressed = page.locator(".timecontrol > button[aria-pressed='true']").evaluate_all("els => els.map(e => e.dataset.range)")
            check(pressed == [key], f"{at}: only the {key} button is marked as pressed {pressed}")
        page.goto(base + "index.html?range=recessions")
        page.wait_for_selector("body[data-ready=true]")
        expect_window(page.evaluate(STATE_JS), specs, starts["recessions"], today, f"{at}, shared link")
        page.goto(base)
        page.wait_for_selector("body[data-ready=true]")

        # The closed boxes
        links = tiles.locator("a").evaluate_all("els => els.map(e => e.getAttribute('href'))")
        check(links == ["job-losses.html", "hiring.html", "duration.html", "recession.html", "economy.html"], f"{at}: each tile links to its page {links}")
        boxes = page.locator("details.sum-more")
        check(boxes.count() == 3 and not any(boxes.evaluate_all("els => els.map(e => e.open)")), f"{at}: three boxes, all closed")
        for box, rows_ in (("recession-gauges", 4), ("credit-figures", 3)):
            page.locator(f"#{box} summary").first.click()
            page.wait_for_timeout(200)
            loc = page.locator(f"#{box}")
            check(loc.evaluate("e => e.open") and loc.locator("tbody tr").count() == rows_ and loc.locator("tbody").is_visible(),
                  f"{at}: the box '{box}' opens with {rows_} rows")
        page.locator("#status-rules summary").click()
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(overflow <= 0, f"{at}: still nothing wider than the screen with every box open ({overflow} px)")
        check("not a probability" in page.locator("#recession-gauges").inner_text(), f"{at}: the gauge count is said not to be a probability")
        page.screenshot(path=str(SHOTS / f"index_{'desktop' if width == 1280 else 'phone'}_open.png"), full_page=True)
        page.click("#theme-toggle")
        page.wait_for_timeout(400)
        check(page.evaluate(STATE_JS)[0]["bg"] == "#1a1a19", f"{at}: dark mode reaches the chart")
        check(not errors, f"{at}: no browser errors {errors[:3]}")
        page.context.close()

    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    now = ""
    for name, selector, what in MOVED:
        if name != now:
            page.goto(base + name)          # the page's HTML is enough here; its charts have their own checks
            now = name
        loc = page.locator(selector)
        check(loc.count() >= 1, f"nothing lost: {what} is on {name}")
    page.context.close()


def check_wp7(browser, base) -> None:
    """Review WP7: warning levels, moved tiles and 'What changed', chart caveats and the score's cards."""
    import re
    print("\n=== Review WP7: warning levels, tiles, caveats, the score's cards ===")
    want = wp7_expected()
    for width, height in ((1280, 900), (400, 860)):
        page = browser.new_context(viewport={"width": width, "height": height}).new_page()
        page.goto(base + "recession.html#warning-levels")          # in a closed box: the address opens it
        page.wait_for_selector("body[data-ready=true]")
        check(page.locator("#warning-levels").is_visible(), f"{width} px: an address inside a closed box opens the box")
        watch = page.locator("#warning-levels li").count()
        check(1 <= watch <= 3, f"{width} px: Recession & Fed 'What to watch' has 1-3 items ({watch})")
        text = page.locator("#warning-levels").inner_text()
        levels = [v for v in want.values() if v in text]
        meters = page.eval_on_selector_all("#warning-levels .meter", "els => els.map(e => e.getAttribute('role') + '|' + e.getAttribute('aria-label'))")
        check(len(levels) >= len(meters) > 0, f"{width} px: the warning levels shown match the data {levels}")
        check(all(re.fullmatch(r"img\|\d+% of the way to amber", m) for m in meters),
              f"{width} px: progress bars have role=img and an aria-label {meters}")
        page.context.close()

    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(base + "recession.html")
    page.wait_for_selector("body[data-ready=true]")
    tiles = page.locator(".number-tiles .tile").all_inner_texts()
    check(page.locator("#card-unemployment-rate .chart-caveat").count() == 1, "Recession & Fed: unemployment chart has its caveat")
    for name in ("job-losses.html", "duration.html"):
        page.goto(base + name)
        page.wait_for_selector("body[data-ready=true]")
        tiles += page.locator(".number-tiles .tile").all_inner_texts()
        if name == "job-losses.html":
            n_changes = page.locator(".changes li").count()
            check(2 <= n_changes <= 4, f"Job Losses: 'What changed this week' has 2-4 items ({n_changes})")
            check("payrolls" in page.locator(".changes").inner_text(), "Job Losses: 'What changed this week' mentions payrolls")
    check(len(tiles) == 5, f"the old front page's 5 number tiles are all shown ({len(tiles)})")
    check(sum("vs. a year ago" in t.split("\n")[0] and "Benefit claims only" in t for t in tiles) == 1,
          "one tile is 'vs. a year ago', labelled as benefit claims only")
    bad = [t.split("\n")[0] for t in tiles if "percentile since 1967" in t or "Sahm" in t]
    check(not bad, f"no tile says 'percentile since 1967' or 'Sahm' {bad}")
    page.context.close()

    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    for name, card in (("job-losses.html", "#card-ic-rate"), ("duration.html", "#card-cc-rate")):
        page.goto(base + name)
        page.wait_for_selector("body[data-ready=true]")
        check(page.locator(f"{card} .chart-caveat").count() == 1, f"{name}: rate chart has its caveat")
        opened = page.eval_on_selector_all("details.chart-source", "els => els.filter(e => e.open).length")
        total = page.locator("details.chart-source").count()
        check(total >= 1 and opened == 0, f"{name}: {total} 'Source and method' boxes, all closed by default")
    page.goto(base + "recession.html#indicators")
    page.wait_for_selector("body[data-ready=true]")
    check(page.locator(".summary .chart-caveat").count() == 1, "Leading: caveat above the summary table")

    page.goto(base + "about.html")
    page.wait_for_selector("body[data-ready=true]")
    traces = page.evaluate("""() => document.getElementById('chart-score-history-long').data.map(t => ({
        name: t.name || '', x: t.x || [], y: t.y || []}))""")
    check(any(t["name"] == "During an event (not a forecast)" for t in traces),
          "Methods: history has a trace 'During an event (not a forecast)'")
    blue = next(t for t in traces if t["name"] == "2000 on: out of sample")
    inside = [x for x, y in zip(blue["x"], blue["y"]) if y is not None and
              ("2001-01" <= x[:7] <= "2002-11" or "2008-03" <= x[:7] <= "2010-05")]
    check(not inside, f"Methods: the blue 2000-on line has no points during the 2001 and 2008 events {inside[:3]}")
    for title in ("Three things to know", "How to use the colours"):
        loc = page.locator(f"section.card h2:text-is('{title}')")
        check(loc.count() == 1 and loc.is_visible(), f"Methods: card '{title}' visible without clicking")
    page.context.close()


def check_wp5(browser, base) -> None:
    """Review WP5: Duration watch card, three new Duration charts (data = source file), labour-flows download."""
    import re
    import pandas as pd
    print("\n=== Review WP5: Duration watch and labour flows ===")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(base + "duration.html")
    page.wait_for_selector("body[data-ready=true]")
    card = page.locator("#card-duration-watch")
    check(card.count() == 1 and "Duration watch" in card.inner_text(), "Duration: 'Duration watch' card present")
    badge = card.locator(".signal").inner_text().strip() if card.count() else ""
    check(re.search(r"Lengthening|Shortening|Steady|Claims (steady|rising)", badge) is not None and "Falling" not in badge,
          f"Duration watch: badge with an overall status word, never 'Falling' ({badge!r})")
    claims_line = card.locator(".watch-claims").inner_text() if card.count() else ""
    check(re.match(r"Benefit claims: (Falling|Steady|Rising|Rising fast)\.", claims_line) is not None,
          f"Duration watch: the tested band is labelled as benefit claims ({claims_line[:40]!r})")
    check("staying on benefits longer" not in page.inner_text("main"), "Duration: never says 'staying on benefits longer'")
    # Review WP8 T2: once the real-time test passed, the card shows the band table (= severity_watch.csv) and its
    # headline uses the wording with fractions; before that, words only and no table
    sys.path.insert(0, str(ROOT / "src" / "site"))
    from common import T2_PASSED
    rows = [[c.strip() for c in r] for r in page.eval_on_selector_all(
        "#card-duration-watch tbody tr", "rows => rows.map(r => [...r.cells].map(c => c.innerText))")]
    sw = pd.read_csv(ROOT / "data" / "model" / "severity_watch.csv")
    want = [[str(int(sw[(sw.outcome == "lt_share_up") & (sw.band == b)].months.iloc[0])),
             f"{sw[(sw.outcome == 'lt_share_up') & (sw.band == b)].share_followed.iloc[0] * 100:.0f}%",
             f"{sw[(sw.outcome == 'median_up') & (sw.band == b)].share_followed.iloc[0] * 100:.0f}%"]
            for b in ("falling", "green", "amber", "red")]
    check(([r[1:] for r in rows] == want) if T2_PASSED else not rows,
          f"Duration watch: band table {'matches severity_watch.csv' if T2_PASSED else 'absent'} ({[r[1:] for r in rows]})")
    head = claims_line
    fractions = ("1 month in 100", "1 time in 6", "more than half the time", "5 times in 6")
    check(any(f in head for f in fractions) == T2_PASSED,
          f"Duration watch: headline {'with' if T2_PASSED else 'without'} fractions ({head!r})")
    pdata = json.loads(page.locator("#page-data").text_content())
    ids = [c["id"] for c in pdata["charts"]]
    check(len(ids) == 10, f"Duration: 10 charts ({len(ids)})")
    flows = pd.read_csv(ROOT / "data" / "processed" / "labor_flows_monthly.csv")
    for cid, col in (("claims-stock-flow", "cc_per_new_claim"), ("job-finding", "job_finding_rate_3m"),
                     ("vacancies-per-unemployed", "vacancies_per_unemployed")):
        spec = next((c for c in pdata["charts"] if c["id"] == cid), None)
        if spec is None:
            check(False, f"Duration: chart {cid} present")
            continue
        got = {r[0]: r[1] for r in spec["table"]["rows"] if r[1] is not None}
        want = {m: round(v, 6) for m, v in zip(flows.month, flows[col]) if pd.notna(v)}
        same = all(abs(got.get(m, 1e9) - v) < 1e-6 for m, v in want.items() if m >= min(got))
        check(same and len(got) > 50, f"Duration: {cid} data = labor_flows_monthly.csv {col} ({len(got)} months)")
    page.goto(base + "data.html")
    check("labor_flows_monthly" in page.content(), "Data page lists labor_flows_monthly")
    check("UNEMPLOY" in page.content(), "Data page lists UNEMPLOY")
    page.context.close()


def check_wp4(browser, base) -> None:
    """Review WP4: no 'deterioration under way' banner in a normal build; with UW_PREVIEW_EVENT=YYYY-MM set when the
    site was built AND when this check runs, the banner shows on Summary, Recession & Fed and Methods with that month."""
    import os
    from datetime import datetime as _dt
    print("\n=== Review WP4: event-under-way banner ===")
    preview = os.environ.get("UW_PREVIEW_EVENT")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    for name in ("index.html", "recession.html", "about.html"):
        page.goto(base + name)
        page.wait_for_selector("body[data-ready=true]")
        notes = page.locator(".event-note").all_inner_texts()
        if preview:
            month = _dt.strptime(preview[:7], "%Y-%m").strftime("%b %Y")
            check(len(notes) == 1 and f"under way since {month}" in notes[0], f"{name}: banner 'under way since {month}' {notes}")
        else:
            check(not notes, f"{name}: no 'deterioration under way' banner in a normal build {notes}")
    page.context.close()


def check_wp6(browser, base) -> None:
    """Review WP6: the leading-indicators table (columns, sort, sentiment last, links), merged NFCI chart, Job Losses
    'job-losers' card."""
    print("\n=== Review WP6: leading indicators ===")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(base + "recession.html#indicators")
    page.wait_for_selector("body[data-ready=true]")
    check(page.locator(".summary").is_visible(), "Leading: the address of the closed box opens it")
    head = page.eval_on_selector_all(".summary thead th", "els => els.map(e => e.innerText.trim())")
    check("Reading vs. history" in head and "Lead in our tests" in head and "Direction" not in head
          and "Percentile" not in head, f"Leading: table header {head}")
    rows = page.eval_on_selector_all(".summary tbody tr", """rows => rows.map(r => ({id: r.dataset.series,
        pct: r.dataset.riskPct === undefined ? null : parseFloat(r.dataset.riskPct),
        link: (r.querySelector('td a') || {}).getAttribute ? r.querySelector('td a').getAttribute('href') : '',
        text: r.innerText}))""")
    ranked = [r["pct"] for r in rows if r["pct"] is not None]
    check(ranked and rows[0]["pct"] == max(ranked), f"Leading: first row has the highest risk_pct ({rows[0]['id']})")
    check(ranked == sorted(ranked, reverse=True), "Leading: ranked rows sorted by risk_pct, highest first")
    last = rows[-1]
    check(last["id"] == "UMCSENT" and "Shown for reference: not ranked" in last["text"] and "none found" in last["text"],
          f"Leading: sentiment row last, 'not ranked', lead 'none found' ({last['id']})")
    nf = [r["link"] for r in rows if r["id"] in ("NFCI", "NFCICREDIT")]
    check(nf == ["#card-financial-conditions"] * 2, f"Leading: both NFCI rows link to the merged chart {nf}")
    lost = []
    for r in rows:
        target, _, anchor = r["link"].partition("#")
        if anchor and f'id="{anchor}"' not in (SITE / (target or "recession.html")).read_text(encoding="utf-8"):
            lost.append(r["link"])
    check(len([r for r in rows if r["link"]]) >= 12 and not lost, f"Leading: every row's link leads to its chart {lost}")
    html = (SITE / "recession.html").read_text(encoding="utf-8")
    check("3-9 mo" not in html and "toward risk" not in html, "Leading: no '3-9 mo' or 'toward risk'")
    check("Sorted by how unusual each reading is on the risky side, most unusual first." in " ".join(html.split()),
          "Leading: sort sentence above the table")
    pdata = json.loads(page.locator("#page-data").text_content())
    fc = next(c for c in pdata["charts"] if c["id"] == "financial-conditions")
    check(fc["table"]["columns"] == ["date", "nfci", "nfci_credit_subindex"], f"Leading: merged NFCI chart columns {fc['table']['columns']}")
    page.goto(base + "economy.html")
    page.wait_for_selector("body[data-ready=true]")
    n_dl = page.locator("[data-csv-menu='sentiment'], [data-png='sentiment']").count()
    check(n_dl == 0, f"Economy & Credit: sentiment chart offers no download ({n_dl})")
    pdata = json.loads(page.locator("#page-data").text_content())
    pm = next(c for c in pdata["charts"] if c["id"] == "permits")
    check(pm["table"]["columns"] == ["date", "permits_pct_change_vs_year_ago"], f"Leading: permits download column {pm['table']['columns']}")
    page.goto(base + "job-losses.html")
    page.wait_for_selector("body[data-ready=true]")
    check(page.locator("#card-job-losers").count() == 1, "Job Losses: 'job-losers' card present")
    page.context.close()


def check_wp9b(browser, base) -> None:
    """Review WP9 items C7, C8, C12, C13, C14 (after the meeting)."""
    import re
    print("\n=== Review WP9b: what-if tables, order on Methods and trigger names, benchmarks, episodes, States ===")
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    # C7: a what-if table under each chart with the toggle: hidden by default, shown when ticked, 2 rows
    for name, cid in (("recession.html", "unemployment-rate"), ("job-losses.html", "ic-rate"), ("duration.html", "cc-rate")):
        page.goto(base + name)
        page.wait_for_selector("body[data-ready=true]")
        tbl = page.locator(f"[data-whatif-table='{cid}']")
        check(tbl.count() == 1 and not tbl.is_visible(), f"{name}: what-if table present and hidden by default")
        page.check(f"input[data-whatif='{cid}']")
        rows = tbl.locator("tbody tr").all_inner_texts()
        check(tbl.is_visible() and len(rows) == 2 and rows[0].startswith("2001-type") and rows[1].startswith("2008-type"),
              f"{name}: what-if table visible after the toggle, 2 rows {[r[:40] for r in rows]}")
        check("A what-if, not a forecast." in tbl.inner_text(), f"{name}: what-if table sentence")
        page.uncheck(f"input[data-whatif='{cid}']")
        check(not tbl.is_visible(), f"{name}: what-if table hidden again when unticked")
    # C8: order on Methods, no '#' column, named rule, lead-time sentence; C12 benchmark sentence; C13 episode list
    page.goto(base + "about.html")
    page.wait_for_selector("body[data-ready=true]")
    order = page.evaluate("""() => { const ids = ['three-things', 'colour-guide', 'horizons', 'card-score-history-long'];
        const els = ids.map(i => document.getElementById(i));
        if (els.some(e => !e)) return null;
        return els.every((e, k) => k === 0 || (els[k - 1].compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING)); }""")
    check(order is True, "Methods: three things, colour guide, other horizons, then the history chart")
    check("<th>#</th>" not in (SITE / "recession.html").read_text(encoding="utf-8"), "Recession & Fed: trigger table has no '#' column")
    body = " ".join(page.inner_text("main").split())
    rec_page = " ".join((SITE / "recession.html").read_text(encoding="utf-8").split())
    check("Red if the Sahm indicator, new claims or continuing claims is red." in rec_page, "Recession & Fed: rule names the triggers")
    check("A warning can show more than 6 months before an event" in body
          and re.search(r"The \d+ tested months are those from 2000 on", body) is not None,
          "Methods: lead-time and tested-months sentences under the event table")
    full = " ".join(page.text_content("main").split())     # includes text inside closed <details> boxes
    check("new claims against their past-year low alone gives about half the full model's skill" in full,
          "Methods: simple-rule benchmark sentence")
    ep = page.locator("#episodes")
    check(ep.count() == 1 and not ep.evaluate("e => e.open"), "Methods: episode list present, closed by default")
    ep_rows = page.eval_on_selector_all("#episodes tbody tr",
                                        "rows => rows.map(r => [...r.cells].map(c => c.textContent.trim()))")
    long_run = [r for r in ep_rows if r[1] == "Nov 2022" and r[0].startswith("Amber")]
    check(len(long_run) == 1 and int(long_run[0][3]) >= 36, f"Methods: 2022-2026 amber run is one long row {long_run}")
    html = " ".join((SITE / name).read_text(encoding="utf-8") for name in
                    ("index.html", "recession.html", "about.html", "duration.html", "job-losses.html", "hiring.html", "economy.html"))
    check(not re.search(r"trigger [124]\b|triggers? 1, 2", html), "no numbered triggers in reader-facing text")
    # C14: States: fixed colour scale, older-reading dots, flag line in the drill-down
    scales = []
    for q in ("", "?from=2016-03-01&to=2021-03-31"):
        page.goto(base + "states.html" + q)
        page.wait_for_selector("body[data-ready=true]")
        page.wait_for_timeout(800)
        scales.append(page.evaluate("() => { const d = document.getElementById('states-map').data[0]; return [d.zmin, d.zmax]; }"))
    check(scales[0] == scales[1], f"States: map colour scale fixed across dates {scales}")
    check("one fixed scale for each measure" in page.locator("#map-footer").inner_text(), "States: map footer states the fixed scale")
    page.goto(base + "states.html")
    page.wait_for_selector("body[data-ready=true]")
    page.wait_for_timeout(800)
    btn = page.locator("#rising-list button").first
    if btn.count():
        name = btn.inner_text()
        btn.click()
        page.wait_for_timeout(500)
        flag = page.locator("#drill-flag").inner_text()
        check("On the watch list" in flag and "rule:" in flag, f"States: drill-down states the watch-list flag ({name}: {flag[:90]}…)")
    page.select_option("#drill-state", "OH")
    page.wait_for_timeout(300)
    check("vs. normal for these weeks" in page.locator("#drill-flag").inner_text(), "States: drill-down gives new claims vs. normal")
    dots = page.evaluate("""() => document.getElementById('states-map').data.filter(t => t.type === 'scattergeo')
        .map(t => t.locations.length)""")
    note = page.locator("#map-missing").inner_text() if page.locator("#map-missing").is_visible() else ""
    check((not dots and "Dot:" not in note) or (dots and "Dot:" in note), f"States: older readings dotted and listed {dots} {note!r}")
    page.context.close()


def check_quarterly_page(browser, base) -> None:
    """Redesign stage 5, Data page: the quarterly table matches the file, the file matches the source data by a second
    calculation, the quarter to date is marked, and the compare tool lines up as the rule says."""
    import csv
    import quarterly_check
    print("\n=== FP&A tools: quarterly table and compare tool ===")
    path = SITE / "data" / "quarterly" / "quarterly.csv"
    check(quarterly_check.main(path) == 0, "Quarterly file: a second calculation from the source data agrees")
    with open(path, newline="") as f:
        file = {(r["measure_id"], r["quarter"]): r for r in csv.DictReader(f)}
    ids = {m for m, _ in file}
    check(not ids & {"UMCSENT", "GDPNOW", "UNRATEMD", "FEDTARMD", "CENSUS_AI_USE"}, "Quarterly file: nothing that may not be shared")
    number = lambda t: float(re.sub(r"[^0-9.\-]", "", t.replace("\u2212", "-")))
    for width in (1280, 390):
        page = browser.new_page(viewport={"width": width, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "data.html")
        page.wait_for_selector("#compare-chart[data-ready]")
        now = page.get_attribute(".quarter-table", "data-current")
        y, q = int(now[:4]), int(now[5])
        name = lambda back: "{}Q{}".format(*divmod(y * 4 + q - 1 - back, 4)[:1], (y * 4 + q - 1 - back) % 4 + 1)
        wrong, seen, partial = [], 0, 0
        for tr in page.locator(".quarter-table tr[data-measure]").all():
            mid = tr.get_attribute("data-measure")
            cells = tr.locator("td.num").evaluate_all("els => els.map(e => [e.childNodes[0].textContent, e.querySelector('small') ? e.querySelector('small').textContent : ''])")
            wanted = [(name(3), "value"), (name(2), "value"), (name(1), "value"), (name(1), "qoq_change"), (name(1), "yoy_change")]
            if len(cells) > 6:
                wanted += [(now, "value"), (now, "qoq_change"), (now, "yoy_change")]
            for (quarter, column), (text, small) in zip(wanted, cells):
                row = file.get((mid, quarter))
                if row is None or row[column] == "":
                    if any(c.isdigit() for c in text):
                        wrong.append((mid, quarter, column, text))
                    continue
                seen += 1
                shown = number(text)
                decimals = len(text.split(".")[1].rstrip("%*ptswkbn ")) if "." in text else 0
                if abs(shown - float(row[column])) > 0.5 * 10 ** -decimals + 0.0002:
                    wrong.append((mid, quarter, column, text, row[column]))
                if column == "value" and row["status"] != "complete":
                    partial += 1
                    if not small:
                        wrong.append((mid, quarter, "not marked as part of a quarter"))
        check(not wrong and seen >= 60, f"{width}px: {seen} table figures match the file {wrong[:3]}")
        check(partial > 0 and "is not finished" in page.locator("#quarterly .why").inner_text(), f"{width}px: quarter to date marked ({partial} cells)")
        text = page.locator("#quarterly").inner_text()
        check("quarter over quarter" in text and "year over year" in text and "nothing is annualised" in text, f"{width}px: QoQ, YoY and 'not annualised' explained")
        check(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{width}px: no sideways scrolling")
        # compare tool: every line is zero-based at month 0, ends where the data end, and has its table
        spec = json.loads(page.locator("#compare-data").text_content())
        zero = -spec["from"]
        for v in spec["views"]:
            page.click(f"[data-compare='{v['id']}']")
            page.wait_for_selector(f"#compare-chart[data-ready='{v['id']}']")
            check(page.locator("[data-compare-table]:visible").count() == 1, f"{width}px: {v['name']}: one table shown")
            near = max(abs(line[zero]) for line in v["lines"].values())
            check(near < (10 if v["unit"] == "%" else 1), f"{width}px: {v['name']}: lines meet at the low (largest distance {near:.2f})")
        page.click("[data-compare='ur']")
        page.wait_for_selector("#compare-chart[data-ready='ur']")
        top = "() => document.getElementById('compare-chart').layout.yaxis.range[1]"
        before = page.evaluate(top)
        notes = page.evaluate("() => document.getElementById('compare-chart').layout.annotations.map(a => a.text)")
        check(any(n.startswith("2020") and "+" in n for n in notes), f"{width}px: 2020 off the scale is stated on the chart {notes}")
        page.check("#compare-fit")
        page.wait_for_timeout(300)
        check(page.evaluate(top) > before * 1.5, f"{width}px: the box fits 2020 on the scale")
        page.uncheck("#compare-fit")
        words = page.locator("#compare").inner_text()
        check("not a forecast" in words and "does not mean a" in words, f"{width}px: compare tool says it is not a forecast")
        if width == 1280:
            # the line-up rule, worked out here from the downloaded data
            with open(ROOT / "data" / "processed" / "UNRATE.csv", newline="") as f:
                ur = [(r["date"], float(r["value"]) if r["value"] else None) for r in csv.DictReader(f)]
            with open(ROOT / "data" / "processed" / "USREC.csv", newline="") as f:
                rec = {r["date"]: r["value"].startswith("1") for r in csv.DictReader(f)}
            dates_ = [d for d, _ in ur]
            lows = {}
            for ep in ("2001", "2008", "2020", "Today"):
                stop = len(ur) if ep == "Today" else next(i for i, d in enumerate(dates_) if d[:4] == ep and rec.get(d))
                begin = max(i for i in range(stop) if rec.get(dates_[i])) + 1
                best = None
                for i in range(begin, stop):
                    three = [v for _, v in ur[max(0, i - 2):i + 1] if v is not None]
                    if len(three) >= 2 and (best is None or round(sum(three) / len(three), 6) <= best[0]):
                        best = (round(sum(three) / len(three), 6), dates_[i])
                lows[ep] = best[1]
                ends_ = [i for i, v in enumerate(spec["views"][0]["lines"][ep]) if v is not None][-1] + spec["from"]
                got = spec["views"][0]["lines"][ep][zero + 1]
                nxt = ur[dates_.index(best[1]) + 1][1]
                check(got is None or abs(got - (nxt - best[0])) < 0.002, f"compare tool: {ep} starts at {best[1][:7]}")
                if ep == "Today":
                    last = max(i for i, (_, v) in enumerate(ur) if v is not None)
                    check(ends_ == last - dates_.index(best[1]), f"compare tool: today's line stops at the latest month ({ends_})")
            page.click("#theme-toggle")
            page.wait_for_timeout(400)
            check(page.evaluate("() => document.getElementById('compare-chart').layout.paper_bgcolor") == "#1a1a19", "compare tool follows dark mode")
            page.screenshot(path=str(SHOTS / "data_fpa_dark.png"), full_page=False)
            page.click("#theme-toggle")
            with page.expect_download() as d:
                page.click("#compare-png")
            check(d.value.suggested_filename == "compare_ur.png", "compare tool: image download")
        for part in ("quarterly", "compare"):
            page.locator("#" + part).screenshot(path=str(SHOTS / f"data_{part}_{width}.png"))
        check(not errors, f"{width}px: no script errors {errors[:2]}")
        page.close()


SWITCH_PAGES = {"job-losses.html": 5, "duration.html": 10, "hiring.html": 3, "recession.html": 8, "economy.html": 6, "ai-work.html": 2}


def check_switch(browser, base, href) -> None:
    """Redesign stage 5: the Level / QoQ / YoY control on every chart that has it, on a desktop and a phone."""
    import csv
    print(f"\n=== FP&A tools: Level / QoQ / YoY on {href} ===")
    with open(SITE / "data" / "quarterly" / "quarterly.csv", newline="") as f:
        file = {(r["measure_id"], r["quarter"]): r for r in csv.DictReader(f)}
    for width in (1280, 390):
        page = browser.new_page(viewport={"width": width, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + href + "?range=5y")
        page.wait_for_selector("body[data-ready='true']")
        specs = {c["id"]: c for c in json.loads(page.locator("#page-data").text_content())["charts"]
                 if page.locator(f"#card-{c['id']} [data-show-note]").count()}
        have = [i for i, c in specs.items() if c.get("quarterly")]
        check(len(have) == SWITCH_PAGES[href], f"{width}px: {len(have)} charts have the switch {have}")
        state = """ids => ids.map(id => { const g = document.getElementById('chart-' + id);
            return { id: id, types: g.data.map(t => t.type || 'scatter'), traces: g.data.length,
                     x: g.data.map(t => t.x), y: g.data.map(t => t.y), shape: g.data.map(t => t.marker && t.marker.pattern ? t.marker.pattern.shape : null),
                     custom: g.data.map(t => t.customdata), range: g.layout.yaxis.range, xr: g.layout.xaxis.range,
                     bands: (g.layout.shapes || []).filter(s => s.name === 'recession').length,
                     title: document.getElementById(id + '-title').textContent }; })"""
        level = {s["id"]: s for s in page.evaluate(state, list(specs))}
        for mode, col in (("qoq", 3), ("yoy", 4)):
            page.click(f"[data-show='{mode}']")
            page.wait_for_selector(f"body[data-show='{mode}']")
            check(f"show={mode}" in page.url and "range=5y" in page.url, f"{width}px {mode}: the address keeps the view ({page.url.split('?')[1]})")
            now = {s["id"]: s for s in page.evaluate(state, list(specs))}
            bad = []
            for i, c in specs.items():
                s, qd = now[i], c.get("quarterly")
                if not qd or (mode == "qoq" and qd["no_qoq"]):
                    if s["traces"] != level[i]["traces"] or s["title"] != level[i]["title"]:
                        bad.append((i, "should stay on Level"))
                    if "Level" not in page.locator(f"#card-{i} [data-show-note]").inner_text():
                        bad.append((i, "no note"))
                    continue
                if set(s["types"]) != {"bar"} or s["traces"] != len(qd["series"]):
                    bad.append((i, "not bars"))
                    continue
                for k, series in enumerate(qd["series"]):
                    rows = [r for r in series["rows"] if r[col] is not None]
                    if s["y"][k] != [r[col] for r in rows]:
                        bad.append((i, "bars differ from the page data"))
                    if (series["rows"][-1][5] == "partial") != (s["shape"][k][-1] == "/") and series["rows"][-1][col] is not None:
                        bad.append((i, "quarter to date not striped"))
                    if series["id"] != "UMCSENT":
                        for r in rows:
                            if abs(float(file[(series["id"], r[0])][f"{mode}_change"]) - r[col]) > 1e-9:
                                bad.append((i, r[0], "differs from the file"))
                if not s["range"][0] <= 0 <= s["range"][1]:
                    bad.append((i, "zero is out of view"))
                if s["bands"] != level[i]["bands"]:
                    bad.append((i, "recession shading lost"))
                visible = [v for xs, ys in zip(s["x"], s["y"]) for x, v in zip(xs, ys) if s["xr"][0][:10] <= x <= s["xr"][1][:10]]
                if visible and (min(visible) < s["range"][0] or max(visible) > s["range"][1]):
                    bad.append((i, "a bar is cut off"))
                if page.locator(f"#card-{i} .whatif-toggle:visible").count():
                    bad.append((i, "what-if box still shown"))
            check(not bad, f"{width}px {mode}: every chart shows the right thing {bad[:4]}")
            check(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{width}px {mode}: no sideways scrolling")
            if width == 1280:
                first = next(i for i in have if specs[i]["downloadable"] and not (mode == "qoq" and specs[i]["quarterly"]["no_qoq"]))
                page.click(f"[data-csv-menu='{first}']")
                with page.expect_download() as d:
                    page.click(f"[data-csv='{first}'][data-scope='full']")
                got = list(csv.DictReader(open(d.value.path(), newline="", encoding="utf-8")))
                same = all(r["value"] == "" or abs(float(r["value"]) - float(file[(r["measure_id"], r["quarter"])]["value"])) < 1e-9 for r in got)
                check(same and len(got) > 50 and d.value.suggested_filename == f"{first}_{mode}_full_history.csv", f"{mode}: CSV holds the quarterly rows ({d.value.suggested_filename})")
            page.click(".timecontrol > button[data-range='2008-09']")
            page.wait_for_timeout(500)
            check(page.evaluate(f"() => document.getElementById('chart-{have[0]}').layout.xaxis.range[0]") < "2009", f"{width}px {mode}: the time control still works")
            page.click(".timecontrol > button[data-range='5y']")
            page.wait_for_timeout(500)
            page.locator(f"#card-{have[-1]}").screenshot(path=str(SHOTS / f"switch_{Path(href).stem}_{mode}_{width}.png"))
        page.reload()
        page.wait_for_selector("body[data-ready='true']")
        check(page.locator("[data-show='yoy'][aria-pressed='true']").count() == 1 and
              any(":" in page.locator(f"#{i}-title").inner_text() and "a year earlier" in page.locator(f"#{i}-title").inner_text() for i in have), f"{width}px: a shared link opens on YoY")
        page.click("#theme-toggle")
        page.wait_for_timeout(500)
        check(page.evaluate(f"() => document.getElementById('chart-{have[0]}').data[0].type") == "bar", f"{width}px: dark mode keeps the view")
        page.click("#theme-toggle")
        page.click("[data-show='level']")
        page.wait_for_selector("body[data-show='level']")
        back = {s["id"]: s for s in page.evaluate(state, list(specs))}
        lost = [i for i in specs if back[i]["traces"] != level[i]["traces"] or back[i]["title"] != level[i]["title"] or back[i]["y"] != level[i]["y"]]
        check(not lost and "show=" not in page.url, f"{width}px: Level comes back unchanged {lost}")
        check(not errors, f"{width}px: no script errors {errors[:2]}")
        page.close()


MENU = [("Summary", "index.html"), ("Losses", "job-losses.html"), ("Hiring", "hiring.html"), ("Duration", "duration.html"),
        ("Recession & Fed", "recession.html"), ("AI & Work", "ai-work.html"), ("Economy & Credit", "economy.html"),
        ("States", "states.html"), ("Data for Analysts", "data.html"), ("Methods", "about.html")]


def check_menu(browser, base) -> None:
    """Redesign stage 6: one row of links on a computer; on a phone a Menu button naming the page, usable by keyboard."""
    print("\n=== Menu ===")
    read = "els => els.map(e => [e.innerText.trim(), e.getAttribute('href')])"
    for width in (1280, 1120, 1119, 400):
        page = browser.new_context(viewport={"width": width, "height": 860}).new_page()
        wrong, wide = [], width >= 1120
        for label, href in MENU:
            page.goto(base + href, wait_until="domcontentloaded")
            row, button = page.locator("nav.pages"), page.locator(".phone-menu > summary")
            if row.is_visible() != wide or button.is_visible() == wide:
                wrong.append((href, "wrong menu for this width"))
                continue
            nav_ = row if wide else page.locator(".phone-menu nav")
            if not wide:
                if nav_.is_visible() or label not in button.inner_text():
                    wrong.append((href, "should start closed and name the page"))
                button.focus()
                page.keyboard.press("Enter")
            items = [tuple(x) for x in nav_.locator("a").evaluate_all(read)]
            if items != MENU:
                wrong.append((href, items))
            if nav_.locator("a[aria-current='page']").evaluate_all(read) != [[label, href]]:
                wrong.append((href, "current page not marked"))
            group = nav_.get_by_role("group", name="Job Market").locator("a").all_inner_texts()
            if [g.strip() for g in group] != ["Losses", "Hiring", "Duration"]:
                wrong.append((href, group))
            boxes = [b for b in (a.bounding_box() for a in nav_.locator("a").all())]
            if wide and max(b["y"] for b in boxes) - min(b["y"] for b in boxes) > 6:
                wrong.append((href, "more than one row"))
            if not wide and min(b["height"] for b in boxes) < 40:
                wrong.append((href, "links too small to tap"))
            if max(b["x"] + b["width"] for b in boxes) > width:
                wrong.append((href, "wider than the screen"))
        check(not wrong, f"{width} px: menu right on all {len(MENU)} pages {wrong[:3]}")
        page.screenshot(path=str(SHOTS / f"menu_{width}.png"))
        page.context.close()


def check_old_addresses(browser, base) -> None:
    """Redesign stage 6: every address that worked before (outlook.html, leading.html, each of their sections) opens the
    new page at that section with the same settings (config/moved_pages.csv); without scripts there are plain links."""
    import csv
    print("\n=== Old addresses ===")
    with open(ROOT / "config" / "moved_pages.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    # Which page a script asks for, without loading the charts of 200 pages: the new page is answered with an empty one
    page.route(re.compile(r"/(recession|about|hiring|economy)\.html"), lambda route: route.fulfill(body="<title>arrived</title>", content_type="text/html"))
    settings = ["", "?range=5y", "?range=2008-09&show=yoy", "?from=2006-01-01&to=2010-12-31", "?show=qoq"]
    wrong = []
    for r in rows:
        target, _, anchor = r["new"].partition("#")
        for q in settings:
            page.goto("about:blank")
            page.goto(base + r["old_page"] + q + ("#" + r["section"] if r["section"] else ""))
            page.wait_for_function("document.title === 'arrived'", timeout=5000)
            default = next(x["range"] for x in rows if x["old_page"] == r["old_page"] and not x["section"])
            want_q = q if not default or "range=" in q or "from=" in q else q + ("&" if q else "?") + f"range={default}"
            want = base + target + want_q + ("#" + anchor if anchor else "")
            if page.url != want:
                wrong.append((r["old_page"], q, r["section"], page.url.replace(base, "")))
    check(not wrong, f"{len(rows)} old addresses, each with {len(settings)} settings, open the right page {wrong[:3]}")
    pages = {n: (SITE / n).read_text(encoding="utf-8") for n in {r["new"].partition("#")[0] for r in rows}}
    lost = [r["new"] for r in rows if "#" in r["new"] and f'id="{r["new"].partition("#")[2]}"' not in pages[r["new"].partition("#")[0]]]
    check(not lost, f"every section they lead to exists {lost}")
    page.context.close()

    # A few for real, charts and all: the reader ends up looking at the section, with the settings applied
    for old, section, start in (("outlook.html?range=2008-09#card-unemployment-rate", "card-unemployment-rate", "2007-01-01"),
                                ("outlook.html?from=2001-01-01&to=2004-12-31#triggers", "triggers", "2001-01-01"),
                                ("outlook.html#stretch-2022-2025", "stretch-2022-2025", None),
                                ("leading.html?range=2020&show=yoy#card-permits", "card-permits", "2019-01-01"),
                                ("leading.html", "indicators", None)):
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(base + old)
        page.wait_for_selector("body[data-ready=true]", timeout=30000)
        page.wait_for_timeout(600)
        box = page.locator("#" + section).bounding_box()
        check(box is not None and -5 <= box["y"] < 900, f"{old}: the section is on the screen ({page.url.replace(base, '')}, {box and round(box['y'])} px from the top)")
        if start:
            shown = [c["x"][0] for c in page.evaluate(STATE_JS) if c["id"] in ("chart-unemployment-rate", "chart-permits")]
            check(shown == [start], f"{old}: the chart starts at {start} {shown}")
        if "show=yoy" in old:
            check(page.locator("[data-show='yoy'][aria-pressed='true']").count() == 1, f"{old}: still shows YoY")
        page.context.close()
    page = browser.new_context(java_script_enabled=False).new_page()
    for old in ("outlook.html", "leading.html"):
        page.goto(base + old)
        hrefs = page.locator("main a").evaluate_all("els => els.map(e => e.getAttribute('href'))")
        bad = [h for h in hrefs if not (SITE / h.split("#")[0].split("?")[0]).exists()
               or ("#" in h and f'id="{h.split("#")[1]}"' not in (SITE / h.split("#")[0].split("?")[0]).read_text(encoding="utf-8"))]
        check(len(hrefs) >= 2 and not bad and page.locator("main").is_visible(), f"{old} without scripts: {len(hrefs)} plain links {bad}")
    page.context.close()


def TODAY_OF(page) -> str:
    return json.loads(page.locator("#page-data").text_content())["today"]


def main() -> int:
    if not (SITE / "index.html").exists():
        sys.exit("site/index.html not found: run python src/site/build_site.py first")
    SHOTS.mkdir(parents=True, exist_ok=True)
    base = serve()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)      # Playwright's own Chromium
        # Every page that has a real link in the top bar
        nav = browser.new_page()
        nav.goto(base)
        links = nav.eval_on_selector_all("nav.pages a[href]", "els => els.map(e => e.getAttribute('href'))")
        nav.close()
        check(len(links) >= 1, f"top bar links: {links}")
        # The checks don't depend on each other, so each one goes to exactly one part (see PART at the top).
        jobs = [check_wording, lambda: check_estimates(browser, base), lambda: check_summary(browser, base)]
        jobs += [lambda f=f: f(browser, base) for f in (check_menu, check_old_addresses, check_phase3, check_wp7, check_wp5, check_wp4, check_wp6, check_wp9b)]
        jobs.append(lambda: check_quarterly_page(browser, base))
        jobs += [lambda h=h: check_switch(browser, base, h) for h in SWITCH_PAGES]
        for href in links:
            if href == "data.html":
                jobs.append(lambda h=href: check_data_page(browser, base + h, base))
            elif href == "about.html":
                jobs.append(lambda h=href: check_text_page(browser, base + h, h))
            elif href != "index.html":              # the Summary page has its own check (check_summary)
                jobs.append(lambda h=href, first=(href == "job-losses.html"): check_page(browser, base + h, h, Path(h).stem,
                                                                      first_page=first))
                if href == "states.html":
                    jobs.append(lambda: check_states(browser, base))
        for job in jobs[PART[0] - 1::PART[1]]:
            job()
        browser.close()

    print(f"\nScreenshots in {SHOTS}")
    print("ALL CHECKS PASSED" if not failures else f"{len(failures)} CHECK(S) FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
