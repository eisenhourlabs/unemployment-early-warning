"""
Hiring page (hiring.html, redesign stage 6): the Summary tile's status, hires / quits / layoffs, payrolls, a table of
eight industries, and four charts on who is working and how employers adjust. Called by build_site.py.
"""

from datetime import datetime

import pandas as pd

import job_losses
import leading
import summary
from common import by_id, fmt_claims, fmt_month, fred, line_chart, lines_chart

INTRO = "When companies stop hiring, people who lose a job stay out of work longer, even if few are being laid off."
SOURCE = "Source: BLS via FRED "
MEANING = {"Solid": "Solid means at least 75,000 jobs a month and a hires rate of 3.5% or more.",
           "Slow": "Slow means fewer than 75,000 jobs a month, or a hires rate below 3.5%.",
           "Shrinking": "Shrinking means payrolls fell on a three-month average."}
INDUSTRIES = [("CES6562000001", "Health care and social assistance"), ("USPBS", "Professional and business services"),
              ("MANEMP", "Manufacturing"), ("USCONS", "Construction"), ("USTRADE", "Retail trade"),
              ("USLAH", "Leisure and hospitality"), ("USGOVT", "Government"), ("USINFO", "Information")]


def signed_jobs(thousands: float) -> str:
    n = round(thousands) * 1000
    return ("+" if n > 0 else "−" if n < 0 else "") + fmt_claims(abs(n))


def status_card(built: datetime) -> dict:
    s = summary.today_statuses(built)[1]["hiring"]
    avg = round(s["avg3"]) * 1000
    moved = "were flat" if avg == 0 else f"{'grew' if avg > 0 else 'fell'} by {fmt_claims(abs(avg))} a month on average"
    text = f"Payrolls {moved} over the three months to {s['month']:%B}"
    if s["hires_month"] is not None:
        text += f", and {s['hires_avg3']:.1f}% of jobs were newly filled each month over the three months to {s['hires_month']:%B}"
    return summary.status_card("Hiring", s, f"{text}. {MEANING[s['word']]}")


def industry_table() -> dict:
    """Change over 12 months, average monthly change over 3 months, and the level, largest 12-month gain first."""
    rows, last = [], None
    for sid, name in INDUSTRIES:
        s = fred(sid).asfreq("MS")
        last = s.index[-1] if last is None else min(last, s.index[-1])
        rows.append({"name": name, "year": s.iloc[-1] - s.iloc[-13], "quarter": (s.iloc[-1] - s.iloc[-4]) / 3, "level": s.iloc[-1]})
    rows.sort(key=lambda r: -r["year"])
    top = max(abs(r["year"]) for r in rows)
    total = fred("PAYEMS").asfreq("MS")
    change = round(total.iloc[-1] - total.iloc[-13]) * 1000
    word = "were unchanged" if change == 0 else f"{'grew' if change > 0 else 'fell'} by {fmt_claims(abs(change))}"
    return {"why": f"All jobs together {word} in the past 12 months.", "asof": fmt_month(last),
            "rows": [{"name": r["name"], "year": signed_jobs(r["year"]), "quarter": signed_jobs(r["quarter"]),
                      "level": f"{r['level'] / 1000:.1f} million", "bar": round(50 * abs(r["year"]) / top), "down": r["year"] < 0}
                     for r in rows]}


def build(built: datetime, losses: dict | None = None) -> dict:
    """losses: what job_losses.build returned, if it is already there."""
    flows = lines_chart(
        "hiring-flows", "Hires, quits and layoffs",
        "Few layoffs with few hires: people keep their jobs, but those without one wait longer.",
        SOURCE + "(JTSHIR, JTSQUR, JTSLDR). Percent of all jobs each month, seasonally adjusted; from December 2000.",
        [(fred("JTSHIR"), "Hires", "Hires"), (fred("JTSQUR"), "Quits", "Quits"), (fred("JTSLDR"), "Layoffs", "Layoffs")],
        "Percent of jobs", "%{y:.1f}%", ["date", "hires_rate_pct", "quits_rate_pct", "layoffs_rate_pct"])
    flows["measures"] = ["JTSHIR", "JTSQUR", "JTSLDR"]
    participation = line_chart(
        "prime-age-participation", "People aged 25 to 54 working or looking for work",
        "If this falls, a low unemployment rate can hide people who have stopped looking.",
        SOURCE + "(LNS11300060). Labor force participation rate, percent of people aged 25 to 54, seasonally adjusted, monthly; "
        "from 1948. Gap: no October 2025 survey.",
        fred("LNS11300060"), "Participation rate", "Percent", "%{y:.1f}%", "participation_rate_25_54_pct")
    # The payrolls chart is the one on the Losses page, built by the same code
    payrolls = by_id((losses or job_losses.build(built))["charts"], "payrolls")
    # Three early signs, moved from the Leading page (redesign stage 6)
    # Temporary help jobs, % change vs. a year ago
    temp_help = line_chart(
        "temp-help", "Temporary help jobs vs. a year ago",
        "Firms usually cut temporary staff before permanent staff.",
        "Source: BLS Current Employment Statistics via FRED (TEMPHELPS). Percent change in temporary help services "
        "employment vs. 12 months earlier, seasonally adjusted, monthly.",
        leading.page_series(fred("TEMPHELPS"), "TEMPHELPS"), "% change vs. a year ago", "% change vs. a year ago",
        "%{y:+.1f}%", "temp_help_pct_change_vs_year_ago", zero_line=True)
    # Average weekly hours, manufacturing
    factory_hours = line_chart(
        "factory-hours", "Average weekly hours, manufacturing",
        "Employers usually cut hours before they cut jobs.",
        "Source: BLS Current Employment Statistics via FRED (AWHMAN). Average weekly hours of production and "
        "nonsupervisory employees, manufacturing, seasonally adjusted, monthly.",
        fred("AWHMAN"), "Weekly hours", "Hours", "%{y:.1f} hours", "avg_weekly_hours_manufacturing")
    # Involuntary part-time work, % change vs. a year ago (review WP6)
    part_time = line_chart(
        "part-time-economic", "Involuntary part-time work vs. a year ago",
        "Employers cut hours before they cut jobs.",
        "Source: BLS Current Population Survey via FRED (LNS12032194). Percent change in the number working part "
        "time for economic reasons vs. 12 months earlier; seasonally adjusted, monthly.",
        leading.page_series(fred("LNS12032194"), "LNS12032194"), "% change vs. a year ago", "% change vs. a year ago",
        "%{y:+.1f}%", "part_time_economic_pct_change_vs_year_ago", zero_line=True)
    early = [temp_help, factory_hours, part_time]
    return {"intro": INTRO, "status": status_card(built), "industries": industry_table(),
            "charts": [flows, *payrolls, participation, *early],
            "sections": [{"charts": [flows, *payrolls]}, {"industries": True, "charts": [participation, *early]}]}
