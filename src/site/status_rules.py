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
