"""
Fixed rules behind the front page's Duration and Hiring status words (redesign stage 2; docs/decisions.md 2026-12-23).

Plain functions on pandas Series, with no page wording, so the site (overview.py, duration.py) and the replay over
past downturns (src/model/front_page_replay.py) use exactly the same rules.
"""

import pandas as pd

MEDIAN_SHARP, LONG_SHARP = 1.5, 3.0       # a "sharp rise" within a year: weeks, points (as in severity_watch.py)
PAYROLL_SLOW = 75.0                       # thousands of jobs a month, 3-month average
HIRES_SLOW = 3.5                          # percent of employment, 3-month average
MAX_AGE_DAYS = 100                        # a survey month older than this is not used
RANK = {"green": 0, "amber": 1, "red": 2}


def monthly(s: pd.Series) -> pd.Series:
    """One row per month, so a month that was never collected (October 2025) stays blank instead of closing up."""
    return s.dropna().sort_index().asfreq("MS")


def avg3(s: pd.Series) -> pd.Series:
    """3-month average; one of the three months may be missing."""
    return monthly(s).rolling(3, min_periods=2).mean()


def year_change(s: pd.Series) -> float:
    """Latest 3-month average minus the same average 12 months earlier."""
    a = avg3(s)
    return round(float(a.iloc[-1] - a.iloc[-13]), 2) if len(a) >= 13 else float("nan")


def survey_status(median: pd.Series, long_share: pd.Series, today=None) -> dict | None:
    """Time out of work in the household survey; None when there is no recent survey month."""
    median, long_share = median.dropna(), long_share.dropna()
    if median.empty or long_share.empty:
        return None
    if today is not None and (pd.Timestamp(today) - median.index[-1]).days > MAX_AGE_DAYS:
        return None
    m, g = year_change(median), year_change(long_share)
    if pd.isna(m) or pd.isna(g):
        return None
    if m >= MEDIAN_SHARP and g >= LONG_SHARP:
        word, colour = "Lengthening fast", "red"
    elif m > 0 and g > 0 and (m >= MEDIAN_SHARP / 2 or g >= LONG_SHARP / 2):
        word, colour = "Lengthening", "amber"
    elif m < 0 and g < 0 and (m <= -MEDIAN_SHARP / 2 or g <= -LONG_SHARP / 2):
        word, colour = "Shortening", "green"
    else:
        word, colour = "Steady", "green"
    return {"word": word, "colour": colour, "median_change": m, "long_change": g}


def duration_status(claims_colour: str, survey: dict | None) -> dict:
    """Overall duration status: colour = the worse of benefit claims and the survey."""
    claims_word = {"green": "Claims steady", "amber": "Claims rising", "red": "Claims rising fast"}[claims_colour]
    if survey is None:
        return {"word": claims_word, "colour": claims_colour}
    colour = max(claims_colour, survey["colour"], key=RANK.get)
    longer = survey["colour"] != "green"
    return {"word": survey["word"] if longer or claims_colour == "green" else claims_word, "colour": colour}


def hiring_status(payems: pd.Series, hires: pd.Series) -> dict:
    """Hiring from payrolls (level, thousands) and the JOLTS hires rate (percent)."""
    p = monthly(payems)
    avg = float(p.iloc[-1] - p.iloc[-4]) / 3
    h = round(float(avg3(hires).iloc[-1]), 2) if hires.dropna().size >= 2 else float("nan")
    if avg < 0:
        word, colour = "Shrinking", "red"
    elif avg < PAYROLL_SLOW or h < HIRES_SLOW:
        word, colour = "Slow", "amber"
    else:
        word, colour = "Solid", "green"
    return {"word": word, "colour": colour, "avg3": avg, "last": float(p.iloc[-1] - p.iloc[-2]), "month": p.index[-1],
            "hires": float(hires.dropna().iloc[-1]) if hires.dropna().size else float("nan"),
            "hires_avg3": h, "hires_month": hires.dropna().index[-1] if hires.dropna().size else None}


# ===========================================================================
# Summary page (redesign stage 4): Job losses, Recession risk, Consumer credit (docs/decisions.md 2026-12-23)
# ===========================================================================
NO_DATA = {"word": "No recent data", "colour": "none"}
CLAIMS_RISING, CLAIMS_JUMP = 0.15, 0.25   # above the lowest 4-week average of the past 52 weeks (config/triggers.csv)
LEVEL_WEEKS = 522                         # the claims rate is compared with its past 10 years
CLAIMS_MAX_AGE = 21                       # days
CREDIT_RISE, CREDIT_FAST = 0.10, 0.20     # change against the same quarter a year earlier
CREDIT_MIN_QUARTERS = 40                  # history needed before "top quarter of its history" means anything
CREDIT_MAX_AGE = {"bank_cards": 255, "new_late_cards": 235, "new_late_autos": 235}       # days
# Days from the date in the file to publication: what was known on a past day (the replay, and "last month" and the
# directions on the page). Jobs, survey and claims lags as in config/model_series.csv
RELEASE_LAG = {"claims": 5, "continuing_claims": 12, "survey": 40, "payrolls": 40, "hires": 77, "yield_curve": 45,
               "current_data": 65, "sahm": 40, "bond_market": 38, "bank_cards": 150, "new_late_cards": 132,
               "new_late_autos": 132}
# Direction: a smaller move than this is "little changed" (claims and card delinquency: share of the earlier value)
STEP = {"claims": 0.05, "payrolls": 25.0, "median_weeks": 0.5, "gauges": 1, "bank_cards": 0.05}
# Each gauge: warning level, months in a row it must hold, oldest usable age in days
GAUGES = {"yield_curve": (30.0, 1, 80), "current_data": (80.0, 3, 110), "sahm": (0.50, 1, 100),
          "bond_market": (50.0, 1, 80)}


def is_old(s: pd.Series, today, days: int) -> bool:
    return s.empty or (today is not None and (pd.Timestamp(today) - s.index[-1]).days > days)


def share_at_or_below(s: pd.Series) -> float:
    """Where the latest value stands in the series: 1.0 = the highest."""
    return float((s <= s.iloc[-1]).mean())


def job_loss_status(claims4: pd.Series, rate4: pd.Series, today=None) -> dict:
    """New claims: rise from the past year's low (4-week average), and level (claims rate) against the past 10 years."""
    claims4, rate4 = claims4.dropna(), rate4.dropna()
    if is_old(claims4, today, CLAIMS_MAX_AGE) or rate4.empty:
        return dict(NO_DATA)
    rise = float(claims4.iloc[-1] / claims4.iloc[-53:-1].min() - 1)
    level = share_at_or_below(rate4.iloc[-LEVEL_WEEKS:])
    if rise >= CLAIMS_JUMP:
        word, colour = "Jumping", "red"
    elif rise >= CLAIMS_RISING:
        word, colour = "Rising", "amber"
    elif level > 0.75:
        word, colour = "High", "amber"
    else:
        word, colour = ("Low" if level <= 0.50 else "Normal"), "green"
    return {"word": word, "colour": colour, "rise": rise, "level": level}


def recession_status(gauges: dict[str, pd.Series], today=None) -> dict:
    """How many of the four gauges (keys of GAUGES) are at a warning level. A count, not a probability."""
    on, usable, old = [], [], []
    for key, (level, months, max_age) in GAUGES.items():
        s = gauges[key].dropna()
        if is_old(s, today, max_age):
            old.append(key)
            continue
        usable.append(key)
        last = s.iloc[-months:]
        if len(last) == months and ((last > level).all() if key == "current_data" else (last >= level).all()):
            on.append(key)
    if len(usable) < 3 and not on:
        return {**NO_DATA, "on": on, "usable": usable, "old": old}
    # One gauge alone is shown without an alarm colour: in the replay it was a false alarm in 64 of 83 months
    word, colour = [("Quiet", "green"), ("One gauge on", "neutral"), ("Warning", "red")][min(len(on), 2)]
    return {"word": word, "colour": colour, "on": on, "usable": usable, "old": old}


def credit_status(measures: dict[str, pd.Series], today=None, min_usable: int = 2) -> dict:
    """Late payments (keys of CREDIT_MAX_AGE), each against the same quarter a year earlier and its own history."""
    change, high = {}, []
    for key, s in measures.items():
        s = s.dropna()
        if is_old(s, today, CREDIT_MAX_AGE[key]):
            continue
        before = s.get(s.index[-1] - pd.DateOffset(years=1))
        if before is None:
            continue
        change[key] = float(s.iloc[-1] / before - 1)
        if len(s) >= CREDIT_MIN_QUARTERS and share_at_or_below(s) > 0.75:
            high.append(key)
    n = len(change)
    if n < min_usable:
        return {**NO_DATA, "change": change, "high": high}
    most = lambda count: count > n / 2
    if most(sum(c >= CREDIT_FAST for c in change.values())):
        word, colour = "Worsening fast", "red"
    elif most(sum(c >= CREDIT_RISE for c in change.values())):
        word, colour = "Worsening", "amber"
    elif most(len(high)):
        word, colour = "High", "amber"
    elif most(sum(c <= -CREDIT_RISE for c in change.values())):
        word, colour = "Improving", "green"
    else:
        word, colour = "Steady", "green"
    return {"word": word, "colour": colour, "change": change, "high": high}


def direction(now, before, measure: str, relative: bool = False, higher_is_worse: bool = True) -> str:
    """'better', 'worse' or 'little changed' (STEP), for display only: it never changes a status."""
    if now is None or before is None or pd.isna(now) or pd.isna(before):
        return "not available"
    move = now / before - 1 if relative else now - before
    if round(abs(move), 6) < STEP[measure]:
        return "little changed"
    return "worse" if (move > 0) == higher_is_worse else "better"
