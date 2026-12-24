# FP&A tools: rules for the quarterly figures, the chart switch and the compare tool

Approved by Troy on 2026-12-23, before anything was built. A rule that looks wrong on real data goes back to Troy; it is
not changed in the code first.

## A. Quarterly rules, series by series
Calendar quarters. "pts" = percentage points. The setting for each series goes in a new config/quarterly_measures.csv.

| Series | Quarter's figure | Change shown in | Why |
| --- | --- | --- | --- |
| UNRATE, U6RATE, LNS14027662, LNS14000036, LNS11300060, LNS13025703 (27+ weeks) | Average of months | pts | Already percentages; a percent of a percent misleads |
| JTSLDR, JTSHIR, JTSQUR, JTS540099HIR | Average of months | pts | Same |
| IURSA | Average of weeks | pts | Same |
| ICSA, CCSA | Average week | % | Quarters have 13 or 14 weeks, so totals do not compare |
| Initial and continuing claims rates (DOL) | Average week | % | They are claims scaled by covered jobs, and the site already compares them in % |
| ICNSA, CCNSA, IURNSA | Average week | % (IURNSA pts); YoY only | Not seasonally adjusted: QoQ would mostly show the season |
| PAYEMS level | Average of months | % | Payroll cost and headcount models use the level |
| PAYEMS jobs added, average month | (last month - last month of previous quarter) / 3 | thousands | Two months compare fairly with three; % fails when the sign flips |
| PAYEMS jobs added, total | Sum of monthly changes | thousands | File only |
| USPRIV, ADPMNUSNERSA, TEMPHELPS, MANEMP, USCONS, USTRADE, USLAH, CES6562000001, USGOVT, USPBS, USINFO, CES6054150001 | Average level | % | Levels |
| UNEMPLOY, UEMPLT5, LNS13026638, LNS13023653, LNS12032194, JTSJOL | Average of months | % | Levels |
| UEMPMED, UEMPMEAN | Average of months | weeks | A change in weeks reads directly |
| AWHMAN | Average of months | hours | Same |
| Job-finding rate, 3-month (ours) | Last month of quarter | pts | Already a 3-month average |
| Openings per unemployed; continuing claims per new claim (ours) | Average of months | same unit | Ratios |
| Exhaustion rate; average weeks paid (DOL, 12-month) | Last month of quarter | pts / weeks; YoY only | Already 12-month averages, so QoQ mixes this quarter with the one a year ago |
| Average weeks entitled; weeks used by those who ran out (DOL, quarterly) | As published | weeks; YoY only | Not seasonally adjusted |
| PERMIT, DSPIC96 | Average of months (annual rate, says so) | % | Published at an annual rate |
| RSAFS | Average month | % | Same % as totals in a full quarter; works for part quarters |
| CPIAUCSL, PCEPILFE | Average index | %, not annualised | Usual quarterly inflation measure |
| PSAVERT | Average of months | pts | Percentage |
| GDPC1 | As published | %, not annualised | Official headlines annualise QoQ, so ours is about a quarter of the headline |
| DFEDTARU, DFEDTARL | Value on last day | pts | A policy setting; averages are in the monthly data |
| DGS2, DGS10, T10Y3M | Average of days | pts | Usual for yields |
| NFCI, NFCICREDIT, Philadelphia and New York factory surveys | Average | index points | Can be zero or negative, so % is meaningless |
| DRTSCILM, DRTSCLCC | As published | pts | Net percent, can be negative |
| DRCCLACBS, NYFED_HHDC cards and autos | As published | pts | Quarterly percentages |
| SAHMREALTIME | Last month of quarter | pts | A signal, read at a date |
| NYFED_RECPROB, RECPROUSM156N, FED_EBP and its probability | Average of months | pts | Percentages |

Left out: IC4WSA and CC4WSA (averages of the claims already used), USREC, state and Weighted figures, our score and
forecasts, GDPNOW and UMCSENT (licence), UNRATEMD and FEDTARMD (reference only), CENSUS_AI_USE (reuse terms not found).

General rules
1. A week belongs to the quarter in which it ends (Saturday). Counting by days instead moves an average by 0.16% in a
   typical quarter and at most 2.5% outside 2020; in 2020 Q1 by 22%, because the first surge week ended on March 21.
2. A full quarter against a full quarter uses all figures in both.
3. If either quarter is incomplete, only months (or weeks, or days) present in BOTH are compared: Oct-Nov with Jul-Aug
   for QoQ, and with Oct-Nov a year earlier for YoY. Quarter-end measures compare the latest value with the end of the
   previous quarter for QoQ, and with the same month or date a year earlier for YoY (changed 2026-12-23, see decisions.md).
4. A month never published stays missing. The quarter is marked "gap", averages the other months, and rule 3 applies.
   Nothing is filled in.
5. Late series: the quarter stays "partial" until its last month is out, even after the calendar quarter ends.
6. Preliminary weeks and weeks estimated from state filings are included and counted in their own columns.
7. A series its publisher has stopped updating keeps its last figure, its date, and a note.
8. Figures are calculated unrounded; the file rounds to 4 decimals, the page to 0-2.

Revisions. When a quarter first becomes complete, its figure is stored once in data/quarterly/first_published.csv and
never overwritten. The file shows that first figure beside today's. It starts with the quarters complete now; older
quarters read "not recorded". It needs one new step in refresh-data.yml, which Troy adds on GitHub.

## B. The file
Published figures only: no forecast ranges (they have their own download).
/data/quarterly/quarterly.csv and /data/quarterly/quarterly.xlsx (one row per measure and quarter, full history).

| Column | 2026 Q3, complete | 2026 Q4, partial | 2025 Q4, gap |
| --- | --- | --- | --- |
| measure_id | UNRATE | UNRATE | UNRATE |
| measure | Unemployment rate | Unemployment rate | Unemployment rate |
| quarter | 2026Q3 | 2026Q4 | 2025Q4 |
| quarter_start | 2026-07-01 | 2026-10-01 | 2025-10-01 |
| value | 4.1333 | 4.05 | 4.45 |
| unit | Percent | Percent | Percent |
| basis | average of months | average of months | average of months |
| status | complete | partial | gap |
| periods | Jul-Sep 2026 | Oct-Nov 2026 | Nov-Dec 2025 |
| periods_present / periods_expected | 3 / 3 | 2 / 3 | 2 / 3 |
| qoq_change | -0.1333 | -0.05 | 0.1 |
| qoq_compares | full quarters | Oct-Nov with Jul-Aug | Nov-Dec with Aug-Sep |
| yoy_change | -0.2 | -0.5 | 0.3 |
| yoy_compares | full quarters | Nov with Nov | Nov-Dec with Nov-Dec |
| change_unit | Percentage points | Percentage points | Percentage points |
| data_through | 2026-09-01 | 2026-11-01 | 2025-12-01 |
| preliminary_periods / estimated_periods | 0 / 0 | 0 / 0 | 0 / 0 |
| first_published | 4.1333 | (blank) | (blank) |
| note | | | No October 2025 household survey |

Sheets: Data (the CSV), By quarter (one column per measure, to read), Measures (unit, basis, source, link, credit),
Columns (dictionary), Revisions (quarters whose figure has changed), About. Columns will not be renamed, removed or reordered;
new ones go at the end. No build time inside, so same data = same bytes.

## C. The switch
One "Show: Level / QoQ / YoY" control per page beside the time control. 34 of 55 charts change (redesign stage 6 pages):
- Losses: claims rate, claims, layoffs, newly unemployed, by reason.
- Duration: claims rate, claims, claims per new claim, median weeks, 27+ weeks, job-finding, openings per unemployed,
  hires; exhaustion and benefit duration (Level and YoY only).
- Hiring: hires / quits / layoffs, prime-age participation, factory hours.
- Recession & Fed: all eight charts. Unemployment rate, yield curve, financial conditions, bank standards, the gauges, rates.
- Economy & Credit: late payments, new late balances, card standards, saving rate, factory surveys, sentiment (no download).
- AI & Work: two charts.
Unchanged, with the words "Level only": charts that already show a change (claims vs a year ago, payrolls, ADP vs BLS,
temp help, part-time, permits), the fixed seasonal chart, the score charts, all States charts. Summary has no switch.
On QoQ or YoY:
- quarterly bars from the same calculation as the file; quarter to date striped and labelled;
- forecast ranges, what-if paths, nowcast and Fed markers are hidden, with a note saying they are on Level;
- the time control and recession shading work as now; the vertical axis always includes zero;
- the address gains ?show=yoy; old links open on Level;
- CSV gives the quarterly rows on screen (file name ends _qoq or _yoy); the Level CSV is unchanged; the image says which.

## D. Compare tool
Result of the rule below, which was written before anything was calculated: lowest unemployment Dec 2000,
May 2007, Feb 2020 and, today, May 2023 (42 months ago). Recessions began 4, 8 and 1 months after those lows.
Measures: unemployment rate, new claims rate, continuing claims rate, payroll jobs, median weeks. JOLTS is out: it
begins in Dec 2000, so 2001 would have no run-up.
Differs from what-if paths: those start at a recession, are applied to today's level and run into the future. This shows
published history only.
Weak point: "today" has had 42 months since its low, far longer than the others had before their recessions, so the lines
compare time since the low, not stage of a downturn. The words on the page must say so.

The line-up rule:
1. Month 0 = the month unemployment was lowest in that expansion: lowest 3-month average of UNRATE (at least 2 of 3
   months present), searched from the first month after the previous NBER recession (USREC) to the last month before the
   next one. A tie takes the LATEST month. Today's data are used (revised), for all four lines alike.
2. Today uses the same rule: from the first month after the last NBER recession to the latest published month.
   It is not lined up with a recession start, because that would say one has begun.
3. If today's low is the latest month, there is nothing to compare yet and the tool says so. If a new low is set, the
   start moves by itself. No one chooses it.
4. Every line shows the CHANGE since month 0 (points, weeks or percent), so all start at zero. Base = the measure's own
   3-month average at month 0. Weekly series are averaged by month first. Values plotted are monthly, not smoothed.
5. Months shown: 12 before to 48 after; longer only if today is already past month 42 (then today + 6).
6. Today's line stops at the latest published month. Nothing is drawn after it. Past lines mark where the recession began.
7. 2020 is always drawn, but the vertical scale fits the other three; its peak is written on the chart and in the table,
   with a tick box to fit it.
Change this only with Troy's approval, and record that it was changed after seeing the chart.
