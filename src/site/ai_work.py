"""
AI & Work page (ai-work.html, redesign stage 6): what to watch, not what AI has done. The evidence that AI changes
employment is weak, so the caution comes first, there is no status, and no text here attributes job losses to AI.
Called by build_site.py.
"""

from datetime import datetime

import pandas as pd

from common import fred, line_chart, lines_chart
from summary import read_other

INTRO = "More businesses say they use AI. These charts follow the places where an effect on jobs would be expected first."
# The study is quoted from its abstract (Census working paper CES-26-25, read 2026-12-23; docs/decisions.md)
CAUTION = {"text": "The evidence so far that AI is changing employment is weak, and none of these charts shows a cause. Interest rates, "
                   "earlier hiring booms and the wider economy move the same lines. In a Census Bureau study covering November 2025 to "
                   "January 2026, AI-related decreases in employment occurred at 2% of firms.",
           "link": ("https://www.census.gov/library/working-papers/2026/adrm/CES-WP-26-25.html", "The study")}
SOURCE = "Source: BLS via FRED "


def year_change(sid: str) -> pd.Series:
    s = fred(sid).asfreq("MS")
    return (100 * (s / s.shift(12) - 1)).dropna()


def build(built: datetime) -> dict:
    use = read_other("CENSUS_AI_USE", "value")
    ai = line_chart(
        "ai-use", "Businesses using AI", "How widespread it is, not what it does to jobs.",
        "Source: U.S. Census Bureau, Business Trends and Outlook Survey. Percent of businesses that used AI in any business function in "
        "the last two weeks; every two weeks from November 2025. Earlier surveys asked a narrower question and are not comparable, so "
        "they are not shown. The wording has since changed again: the survey now says “Super Intelligence (SI)” instead of AI.",
        use, "Businesses using AI", "Percent of businesses", "%{y:.1f}%", "businesses_using_ai_pct", monthly=False,
        x_hover="Two weeks to %b %-d, %Y", downloadable=False)
    ai["fixed"] = [f"{use.index[0] - pd.Timedelta(days=10):%Y-%m-%d}", f"{use.index[-1] + pd.Timedelta(days=10):%Y-%m-%d}"]
    ai["fixed_note"] = "All the comparable figures there are, whatever the time setting."
    ai["no_download_note"] = "Chart only: we found no reuse terms for this survey's file."

    young = lines_chart(
        "graduates-young", "Unemployment: ages 20 to 24, everyone, graduates",
        "Entry-level and graduate office jobs are where an effect is most often expected first.",
        SOURCE + "(LNS14000036, UNRATE, LNS14027662). Percent, seasonally adjusted, monthly, from 1990; graduates (bachelor's degree or "
        "higher, ages 25 and over) from 1992. Gap: no October 2025 survey.",
        [(fred("LNS14000036"), "Ages 20 to 24", "20–24"), (fred("UNRATE")["1990":], "Everyone", "All"),
         (fred("LNS14027662"), "Graduates, 25 and over", "Graduates")],
        "Percent", "%{y:.1f}%", ["date", "ages_20_24_pct", "everyone_pct", "graduates_25_and_over_pct"])
    young["measures"] = ["LNS14000036", "UNRATE", "LNS14027662"]

    jobs = lines_chart(
        "ai-industry-jobs", "Jobs in computer services and information, vs. a year ago",
        "Industries among the heavier users of AI. Other causes are just as possible: both have ups and downs of their own.",
        SOURCE + "(CES6054150001, USINFO, PAYEMS). Percent change vs. 12 months earlier, seasonally adjusted, monthly.",
        [(year_change("CES6054150001"), "Computer systems design", "Computer"), (year_change("USINFO"), "Information", "Information"),
         (year_change("PAYEMS")["1991":], "All jobs", "All jobs")],
        "% change vs. a year ago", "%{y:+.1f}%",
        ["date", "computer_systems_design_pct_change", "information_pct_change", "all_jobs_pct_change"], zero_line=True)

    hires = lines_chart(
        "professional-hires", "Hiring in professional and business services",
        "If companies needed fewer new office workers, this line would fall against all jobs.",
        SOURCE + "(JTS540099HIR, JTSHIR). Hires as a percent of jobs, seasonally adjusted, monthly, from December 2000.",
        [(fred("JTS540099HIR"), "Professional and business services", "Professional"), (fred("JTSHIR"), "All jobs", "All jobs")],
        "Percent of jobs", "%{y:.1f}%", ["date", "professional_business_hires_rate_pct", "all_hires_rate_pct"])
    hires["measures"] = ["JTS540099HIR", "JTSHIR"]
    charts = [ai, young, jobs, hires]
    return {"intro": INTRO, "caution": CAUTION, "charts": charts, "sections": [{"charts": charts}]}
