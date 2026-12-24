"""
Summary page (index.html, redesign stage 4): one sentence, five status tiles, what changed, what to watch, one chart.
At most 250 words before anything is opened. Called by build_site.py.

The status rules are in status_rules.py (docs/decisions.md 2026-12-23) and are the ones replayed over past downturns by
src/model/front_page_replay.py and src/model/summary_replay.py. This module only reads the data and writes the words.
"""

from datetime import datetime
from functools import lru_cache

import pandas as pd

import status_rules as rules
from common import (MODEL, PROCESSED, claims_weekly, dol_note, duration_watch, fmt_claims, fred, is_estimate,
                    line_chart, model_output, signal)
from overview import event_under_way

CENTRAL = "America/Chicago"
# Gauge table: name, what it says, how its value and warning level read, link
GAUGE_TEXT = {
    "yield_curve": ("Yield curve (New York Fed)", "Chance of a recession 12 months ahead", "{:.0f}%", "30% or more",
                    "https://www.newyorkfed.org/research/capital_markets/ycfaq"),
    "bond_market": ("Corporate bond market (Fed Board staff)", "Chance of a recession within 12 months", "{:.0f}%",
                    "50% or more (our choice)", "https://www.federalreserve.gov/econres/notes/feds-notes/"
                    "updating-the-recession-risk-and-the-excess-bond-premium-20161006.html"),
    "current_data": ("Jobs, income, output and sales (Chauvet-Piger)", "Chance that a recession is already on", "{:.0f}%",
                     "Above 80%, three months running", "https://fred.stlouisfed.org/series/RECPROUSM156N"),
    "sahm": ("Unemployment's rise (Sahm rule)", "Points above its low of the past year", "{:.2f}", "0.50 or more",
             "https://fred.stlouisfed.org/series/SAHMREALTIME"),
}
CREDIT_TEXT = {
    "bank_cards": ("Card balances 30+ days late, at banks", "https://fred.stlouisfed.org/series/DRCCLACBS"),
    "new_late_cards": ("Card balances that became 90+ days late", "https://www.newyorkfed.org/microeconomics/hhdc"),
    "new_late_autos": ("Auto loan balances that became 90+ days late", "https://www.newyorkfed.org/microeconomics/hhdc"),
}
# Short parts of the opening sentence
JOBS_CLAUSE = {"Low": "layoffs are low", "Normal": "layoffs are at normal levels", "Rising": "layoffs are rising",
               "Jumping": "layoffs are rising fast", "High": "layoffs are high but no longer rising"}
HIRING_CLAUSE = {"Solid": "hiring is solid", "Slow": "hiring is slow", "Shrinking": "payrolls are shrinking"}
TIME_CLAUSE = {"Lengthening": "people are taking longer to find work", "Lengthening fast": "people are taking longer to find work",
               "Shortening": "people are finding work faster", "Steady": "time out of work is steady",
               "Claims steady": "time out of work is steady", "Claims rising": "more people are on benefits than a year ago",
               "Claims rising fast": "many more people are on benefits than a year ago"}


# ===========================================================================
# Data, and the five statuses on any day
# ===========================================================================
def read_other(sid: str, column: str) -> pd.Series:
    """A series that is not on FRED, or not in the usual two-column form."""
    return pd.read_csv(PROCESSED / f"{sid}.csv", parse_dates=["date"]).set_index("date")[column].dropna()


def load() -> dict[str, pd.Series]:
    """Every series behind the tiles, under the names used in status_rules.RELEASE_LAG (rate and survey: see KEY)."""
    weekly = claims_weekly().set_index("week_ended")
    cc4 = fred("CCSA").rolling(4).mean().dropna()
    return {"claims": fred("IC4WSA"), "claims_rate": weekly["ic_rate_sa_4wk_per10k"].dropna(),
            "continuing_claims": (cc4 / cc4.shift(52) - 1).dropna(),
            "payrolls": fred("PAYEMS"), "hires": fred("JTSHIR"), "median_weeks": fred("UEMPMED"),
            "long_share": fred("LNS13025703"),
            "yield_curve": read_other("NYFED_RECPROB", "value"), "current_data": fred("RECPROUSM156N"),
            "sahm": fred("SAHMREALTIME"), "bond_market": read_other("FED_EBP", "recession_prob_pct"),
            "bank_cards": fred("DRCCLACBS"), "new_late_cards": read_other("NYFED_HHDC", "card_pct"),
            "new_late_autos": read_other("NYFED_HHDC", "auto_pct")}


LAG_KEY = {"claims_rate": "claims", "median_weeks": "survey", "long_share": "survey"}


def known_by(data: dict, day) -> dict:
    """The same series cut back to what had been published by a past day (today's revised figures)."""
    cut = lambda k, s: s[s.index + pd.Timedelta(days=rules.RELEASE_LAG[LAG_KEY.get(k, k)]) <= day]
    return {k: cut(k, s) for k, s in data.items()}


def statuses(d: dict, day) -> dict[str, dict]:
    """The five statuses from the series known on `day`."""
    pick = lambda keys: {k: d[k] for k in keys}
    return {"jobs": rules.job_loss_status(d["claims"], d["claims_rate"], day),
            "hiring": rules.hiring_status(d["payrolls"], d["hires"]),
            "time": rules.duration_status(duration_watch(d["continuing_claims"].iloc[-1])["colour"],
                                          rules.survey_status(d["median_weeks"], d["long_share"], day)),
            "risk": rules.recession_status(pick(rules.GAUGES), day),
            "credit": rules.credit_status(pick(rules.CREDIT_MAX_AGE), day)}


@lru_cache(maxsize=1)
def today_statuses(built: datetime) -> tuple[dict, dict]:
    """(series, the five statuses) today. The Hiring, Recession & Fed and Economy & Credit pages read their status here, so a
    page never disagrees with its tile."""
    today = pd.Timestamp(pd.Timestamp(built).tz_convert(CENTRAL).date())
    data = load()
    return data, statuses(data, today)


def status_card(title: str, status: dict, text: str) -> dict:
    """The status card at the top of a page (templates/topic.html)."""
    return {"title": title, "word": status["word"], "colour": status["colour"], "icon": signal(status["colour"])["icon"], "text": text}


# ===========================================================================
# Words
# ===========================================================================
def sentence(st: dict[str, dict]) -> str:
    """The opening sentence from the status words. Good and bad news are joined by "but"; consumer credit and the
    recession gauges are added only when they are not calm."""
    parts = [(JOBS_CLAUSE.get(st["jobs"]["word"]), st["jobs"]["colour"]),
             (HIRING_CLAUSE[st["hiring"]["word"]], st["hiring"]["colour"]),
             (TIME_CLAUSE[st["time"]["word"]], st["time"]["colour"])]
    parts = [p for p in parts if p[0]]
    good = [text for text, colour in parts if colour == "green"]
    bad = [text for text, colour in parts if colour != "green"]
    if bad and st["time"]["word"] in ("Steady", "Claims steady"):      # steady is worth saying only when all is well
        good = [g for g in good if g != TIME_CLAUSE["Steady"]]
    join = lambda items: items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
    high = JOBS_CLAUSE["High"]
    if high in bad:                                            # that part already has its own "but"
        rest = [b for b in bad if b != high] + good
        text = high + (", and " + join(rest) if rest else "")
    elif good and bad:
        first, second = (good, bad) if st["jobs"]["colour"] in ("green", "none") else (bad, good)
        text = f"{join(first)}, but {join(second)}"
    else:
        text = join(good or bad)
    out = text[0].upper() + text[1:] + "."
    if st["credit"]["word"].startswith("Worsening"):
        out += " More borrowers are falling behind on payments."
    elif st["credit"]["word"] == "High":
        out += " Late payments are high."
    n = len(st["risk"].get("on", []))
    if n:
        out += f" {n} of {len(st['risk']['usable'])} recession gauges {'is' if n == 1 else 'are'} at a warning level."
    return out


def quarter(day: pd.Timestamp) -> str:
    return f"{day:%B}–{day + pd.DateOffset(months=2):%B %Y}"


def spark(s: pd.Series, label: str) -> str:
    """A small trend line (last 2 years) as inline SVG. The picture carries no figure the tile does not give in words."""
    s = s[s.index >= s.index[-1] - pd.DateOffset(years=2)]
    lo, hi = float(s.min()), float(s.max())
    span = (s.index[-1] - s.index[0]).days or 1
    xy = [(2 + 96 * (t - s.index[0]).days / span, 26 - 22 * ((v - lo) / (hi - lo) if hi > lo else 0.5))
          for t, v in s.items()]
    points = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    return (f'<svg class="spark tile-spark" viewBox="0 0 100 30" preserveAspectRatio="none" role="img" '
            f'aria-label="{label}, last 2 years"><polyline class="spark-now" points="{points}"/></svg>')


def on_or_before(s: pd.Series, when: pd.Timestamp):
    s = s[s.index <= when]
    return None if s.empty else float(s.iloc[-1])


def directions(s: pd.Series, measure: str, relative=False, higher_is_worse=True) -> tuple[str, str]:
    """The main measure now against 3 and 12 months earlier. The date itself must exist for monthly and quarterly data."""
    last = s.index[-1]
    then = ([s.iloc[-1 - w] if len(s) > w else None for w in (13, 52)] if measure == "claims" else
            [s.get(last - pd.DateOffset(months=m)) for m in (3, 12)])
    return tuple(rules.direction(float(s.iloc[-1]), b, measure, relative, higher_is_worse) for b in then)


def gauge_counts(data: dict, today: pd.Timestamp) -> pd.Series:
    """How many gauges were at a warning level at the end of each of the last 24 months, and today."""
    ends = [d for d in pd.date_range(end=today, periods=25, freq="ME") if d < today]
    counts = {d: len(statuses(known_by(data, d), d)["risk"]["on"]) for d in ends}
    counts[today] = len(statuses(data, today)["risk"]["on"])
    return pd.Series(counts, dtype=float)


def tiles(data: dict, st: dict, today: pd.Timestamp, estimated: bool) -> list[dict]:
    """The five tiles, in reading order."""
    claims, cards = data["claims"], data["bank_cards"]
    payroll3 = (rules.monthly(data["payrolls"]).diff(3) / 3).dropna()
    median3 = rules.avg3(data["median_weeks"]).dropna()
    hires3 = rules.avg3(data["hires"]).dropna()
    counts = gauge_counts(data, today)
    h, risk = st["hiring"], st["risk"]
    week = claims.index[-1]
    out = [{"name": "Job losses", "status": st["jobs"], "figure": f"{fmt_claims(claims.iloc[-1])}",
            "unit": "new benefit claims a week", "asof": f"Week ending {week:%b} {week.day}" + (", estimated" if estimated else ""),
            "dir": directions(claims, "claims", relative=True), "spark": spark(claims, "New claims"),
            "link": ("job-losses.html", "Job Losses →")}]
    by_hires = h["word"] == "Slow" and h["avg3"] >= rules.PAYROLL_SLOW       # slow because of the hires rate alone
    avg = round(h["avg3"]) * 1000
    out.append({"name": "Hiring", "status": h,
                "figure": f"{h['hires_avg3']:.1f}%" if by_hires else f"{'+' if avg > 0 else '−' if avg < 0 else ''}{fmt_claims(abs(avg))}",
                "unit": "of jobs newly filled each month" if by_hires else "jobs a month",
                "asof": f"3 months to {(h['hires_month'] if by_hires else h['month']):%B}",
                "dir": directions(payroll3, "payrolls", higher_is_worse=False),
                "spark": spark(hires3 if by_hires else payroll3, "Hires rate" if by_hires else "Average monthly job growth"),
                "link": ("duration.html#card-jolts-hires", "Hires →") if by_hires else ("job-losses.html#card-payrolls", "Payrolls →")})
    by_claims = st["time"]["word"].startswith("Claims")
    cc = data["continuing_claims"]
    med = data["median_weeks"]
    out.append({"name": "Time out of work", "status": st["time"],
                "figure": f"{'+' if cc.iloc[-1] > 0 else '−'}{abs(cc.iloc[-1]) * 100:.0f}%" if by_claims else f"{med.iloc[-1]:.1f} weeks",
                "unit": "people on benefits vs. a year ago" if by_claims else "typical time so far",
                "asof": f"Week ending {cc.index[-1]:%b} {cc.index[-1].day}" if by_claims else f"{med.index[-1]:%B}",
                "dir": directions(median3, "median_weeks"),
                "spark": spark(median3, "Median weeks out of work"), "link": ("duration.html", "Duration →")})
    n_old = len(risk["old"])
    months = sorted({data[k].index[-1] for k in risk["usable"]})
    was = [on_or_before(counts, today - pd.DateOffset(months=m)) for m in (3, 12)]
    out.append({"name": "Recession risk", "status": risk, "figure": f"{len(risk['on'])} of {len(risk['usable'])}",
                "unit": "gauges at a warning level" + (f"; {n_old} out of date" if n_old else ""),
                "asof": "" if not months else f"{months[0]:%B}" if months[0] == months[-1] else f"{months[0]:%B}–{months[-1]:%B}",
                "dir": tuple(rules.direction(len(risk["on"]), b, "gauges") for b in was),
                "spark": spark(counts, "Gauges at a warning level"), "link": ("#recession-gauges", "Gauges ↓")})
    q = cards.index[-1]
    out.append({"name": "Consumer credit", "status": st["credit"], "figure": f"{cards.iloc[-1]:.1f}%",
                "unit": "of card balances late", "asof": f"{q:%b}–{q + pd.DateOffset(months=2):%b}, months old",
                "dir": directions(cards, "bank_cards", relative=True), "spark": spark(cards, "Card balances late"),
                "link": ("#credit-figures", "Figures ↓")})
    for t in out:
        t["icon"] = signal(t["status"]["colour"])["icon"]
    return out


NAMES = {"jobs": "Job losses", "hiring": "Hiring", "time": "Time out of work", "risk": "Recession risk", "credit": "Consumer credit"}


def what_changed(data: dict, st: dict, before: dict, ur: pd.Series) -> list[str]:
    """Three lines: status words against a month ago, the jobs report, new claims against four weeks earlier."""
    moved = [f"{NAMES[k]} moved from {before[k]['word']} to {st[k]['word']}" for k in st if before[k]["word"] != st[k]["word"]]
    lines = ["; ".join(moved) + "." if moved else "No status changed."]
    d = round(ur.iloc[-1] - ur.iloc[-2], 1)
    unemployment = "was unchanged at" if d == 0 else "rose to" if d > 0 else "fell to"
    p = data["payrolls"].iloc[-1] - data["payrolls"].iloc[-2]
    payrolls = "were unchanged" if round(p) == 0 else f"{'rose' if p > 0 else 'fell'} {fmt_claims(abs(p) * 1000)}"
    lines.append(f"Unemployment {unemployment} {ur.iloc[-1]:.1f}% in {ur.index[-1]:%B}; payrolls {payrolls}.")
    now, then = data["claims"].iloc[-1], data["claims"].iloc[-5]
    move = "the same as" if now == then else f"{'up' if now > then else 'down'} from {fmt_claims(then)}"
    lines.append(f"New claims: {fmt_claims(now)} a week, {move}" + (" four weeks ago." if now == then else "."))
    return lines


def notes(m: dict, estimated: bool) -> list[dict]:
    """One short line each, only while something is unusual. The full text is on the page the link leads to."""
    out = []
    on, since = event_under_way(m["live"] or {})
    if on:
        when = f" since {pd.Timestamp(since + '-01'):%b %Y}" if since else ""
        out.append({"cls": "event-note", "text": f"Deterioration under way{when} (provisional).", "link": ("outlook.html", "Outlook →")})
    if estimated:
        out.append({"cls": "", "text": "Weekly claims report delayed; new claims estimated from state filings.",
                    "link": ("job-losses.html", "Job Losses →")})
    elif m.get("claims_delayed"):
        out.append({"cls": "", "text": "Weekly claims report late; last published figures shown.",
                    "link": ("job-losses.html", "Job Losses →")})
    if "jobs report (scheduled" in m["note"]:
        out.append({"cls": "", "text": "Monthly jobs report late; last published figures shown.",
                    "link": ("outlook.html", "Outlook →")})
    if dol_note("DOL_AR539"):
        out.append({"cls": "", "text": "State and benefit-duration figures are out of date (Labor Department website).", "link": ("states.html", "States →")})
    return out


# ===========================================================================
# The boxes that stay closed until opened
# ===========================================================================
def gauge_table(data: dict, risk: dict) -> list[dict]:
    rows = []
    for k, (name, says, fmt, level, link) in GAUGE_TEXT.items():
        s = data[k]
        state = "Out of date" if k in risk["old"] else "At a warning level" if k in risk["on"] else "Below"
        rows.append({"name": name, "says": says, "value": fmt.format(s.iloc[-1]).replace("-", "−"), "level": level,
                     "asof": f"{s.index[-1]:%b %Y}", "state": state, "link": link})
    return rows


def credit_table(data: dict) -> list[dict]:
    rows = []
    for k, (name, link) in CREDIT_TEXT.items():
        s = data[k]
        before = s.get(s.index[-1] - pd.DateOffset(years=1))
        rank = rules.share_at_or_below(s) * 100
        rows.append({"name": name, "value": f"{s.iloc[-1]:.2f}%", "before": "—" if before is None else f"{before:.2f}%",
                     "rank": f"Higher than or equal to {rank:.0f}% of quarters since {s.index[0].year}", "asof": quarter(s.index[-1]),
                     "link": link})
    return rows


def record() -> dict:
    """How the statuses did in the replay (data/model/summary_replay_summary.csv and front_page_replay_summary.csv)."""
    s = pd.read_csv(MODEL / "summary_replay_summary.csv")
    s = s[s.period.str.startswith("All")].set_index("status")
    f = pd.read_csv(MODEL / "front_page_replay_summary.csv").set_index("period").filter(like="All", axis=0).iloc[0]
    of = lambda k: f"{int(s.loc[k, 'false_alarms'])} of {int(s.loc[k, 'warnings_judged'])}"
    return {"jobs": of("jobs"), "risk": of("risk"), "credit": of("credit"),
            "time": f"{int(f.lengthening_false)} of {int(f.lengthening_judged)}"}


def unemployment_trend(ur: pd.Series) -> dict:
    c = line_chart("unemployment-trend", "Unemployment rate", "", "", ur, "Unemployment rate", "Percent",
                   "%{y:.1f}%", "unemployment_rate_pct")
    c["figure"]["layout"]["xaxis"]["nticks"] = 6       # few date labels: they count towards the page's 250 words
    return c


def build(built: datetime) -> dict:
    today = pd.Timestamp(pd.Timestamp(built).tz_convert(CENTRAL).date())
    data, st = today_statuses(built)
    m = model_output(built)
    last = claims_weekly().dropna(subset=["ic_rate_sa"]).iloc[-1]
    estimated = is_estimate(last.source_initial)
    month_ago = today - pd.DateOffset(months=1)
    before = statuses(known_by(data, month_ago), month_ago)
    ur = fred("UNRATE")
    return {"sentence": sentence(st), "tiles": tiles(data, st, today, estimated), "notes": notes(m, estimated),
            "changes": what_changed(data, st, before, ur), "gauges": gauge_table(data, st["risk"]),
            "credit": credit_table(data), "record": record(), "charts": {"unemployment": unemployment_trend(ur)}}
