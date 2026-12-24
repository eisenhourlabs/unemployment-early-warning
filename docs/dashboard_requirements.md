# Dashboard requirements

Requirements the Phase 2 dashboard must meet. Add new ones here with the date; record the reasoning
for design decisions in `docs/decisions.md`.

## DOL claims rates (added 2026-11-07)

1. Chart the **SA initial claims rate** and the **SA continuing claims rate**
   (`data/processed/dol/claims_rates_weekly.csv`: `ic_rate_sa`, `cc_rate_sa`, in percent of covered employment).
   - Long history: the full series from 1995.
   - Recession shading for NBER recessions in the window (2001, 2007-09, 2020).
   - Preliminary weeks visibly marked: weeks whose `source_initial` / `source_continued` is
     "news release, advance" or "news release, revised" must look different from "ETA 539" weeks
     (e.g. hollow markers or a dashed segment), with a legend note that they are preliminary and will be
     replaced by the official ETA 539 figures.

## Downloads (added 2026-11-07)

2. Every DOL series and the merged weekly table must be downloadable as **CSV and XLSX**:
   - `national_weekly.csv` (merged table, with its source columns)
   - `national_weekly_eta539.csv`, `seasonal_factors.csv`
   - `claims_rates_weekly.csv`, `exhaustion_duration_monthly.csv`, `benefit_duration_quarterly.csv`
   - `ar539.csv`, `ar5159.csv`, `ar218.csv` (state detail; plain column names)
   - Each download should include, or link to, the column descriptions in `config/dol_columns.csv`.

Note (2026-11-07): on the site the SA initial claims rate is shown per 10,000 covered workers
(`ic_rate_sa` x 100) and the continuing claims rate in percent, per docs/phase2_design.md decision 2.
The data files keep percent.

## Summary page (redesign stage 4, 2026-12-23; replaces the Overview)
- The answer in under a minute: at most 250 words before anything is opened (the menu, data line and footer, the same on every
  page, are not counted; the chart's axis labels are). `src/checks/check_site.py` enforces it.
- One sentence built from the statuses; five tiles (Job losses, Hiring, Time out of work, Recession risk, Consumer credit), each
  with a status word and icon, its figure, direction over 3 and 12 months, a trend line, the date of its figure and a link; three
  lines of changes; the next release dates; one unemployment chart (2 years, 10 years, past recessions); three closed boxes.
- Recession risk is a count of gauges, never a probability of our own. The early-warning score is not on this page.
- Unusual conditions (deterioration under way, late or estimated claims, late jobs report, state data out of date) show as one
  short line above the sentence, only while they last.

## Detail pages
Menu (redesign stage 6): Summary; Job Market (Losses, Hiring, Duration); Recession & Fed; AI & Work; Economy & Credit; States;
Data for Analysts; Methods. One row of links on a computer, one Menu button naming the page on narrower screens.
- Methods (`about.html`): definitions, sources, updates; the score, labelled experimental, with the recession test beside it, its
  track record and method; "Three things to know" and "How to use the colours" without clicking.
- Recession & Fed: the Summary tile's status with its four gauges and their record; what the Fed expects, rates and lending; the
  unemployment rate with forecast ranges; closed boxes for "What to watch", the triggers and the leading-indicators table.
- Hiring, Economy & Credit: the Summary tile's status, then charts. AI & Work: the caution first, no status, and nothing that
  attributes job losses to AI.
- Old addresses (`outlook.html`, `leading.html` and each of their sections) open the new page with the same settings
  (`config/moved_pages.csv`; checked in the browser).
- Losses: "What changed this week" (unusual moves first) and the new-claims tiles. Duration: the benefit tiles.
- Charts with an important limit show it as a caveat under the chart; long footers fold into "Source and method".
