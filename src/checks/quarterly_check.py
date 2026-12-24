"""
Second calculation of the quarterly file (redesign stage 5). It shares no code with src/site/quarterly.py and does not
use pandas: it reads the downloaded data with Python's csv module, works each quarter out from the rules in
docs/quarterly_rules.md, and compares value, QoQ, YoY and status with the file.

Run:  python src/checks/quarterly_check.py path/to/quarterly.csv
Exit code 1 if anything differs by more than 0.0001 (the file has 4 decimals).
Weeks estimated from state filings are not known here, so during a delayed claims release the newest quarter of the
claims measures is skipped, and the script says so.
"""

import csv
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P = ROOT / "data" / "processed"
FILES = {"claims": ("dol/claims_rates_weekly.csv", "week_ended"), "flows": ("labor_flows_monthly.csv", "month"),
         "exhaustion": ("dol/exhaustion_duration_monthly.csv", "month_ended"),
         "ar218": ("dol/benefit_duration_quarterly.csv", "quarter_ended")}


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def load(m):
    """{date: number} for one measure."""
    name, day = FILES.get(m["table"], (f"{m['series_id']}.csv", "date"))
    data = {date.fromisoformat(r[day][:10]): float(r[m["column"]]) for r in rows(P / name)
            if r.get("state", "US") == "US" and r[m["column"]] not in ("", "nan")}
    if m["table"] == "diff":
        before = lambda d: date(d.year - (d.month == 1), (d.month - 2) % 12 + 1, 1)
        data = {d: v - data[before(d)] for d, v in data.items() if before(d) in data}
    return {d: v * float(m["scale"]) for d, v in sorted(data.items())}


def bounds(q):
    y, n = q
    return date(y, 3 * n - 2, 1), (date(y + 1, 1, 1) if n == 4 else date(y, 3 * n + 1, 1)) - timedelta(days=1)


def back(q, k):
    i = q[0] * 4 + q[1] - 1 - k
    return i // 4, i % 4 + 1


def one_measure(m):
    """{quarter: (value, status, qoq, yoy)}"""
    data, freq = load(m), m["frequency"]
    newest, oldest = max(data), min(data)
    inside = defaultdict(dict)
    for d, v in data.items():
        q = (d.year, (d.month + 2) // 3)
        place = {"M": d.month, "W": (d.day + 31 * d.month), "D": (d - bounds(q)[0]).days, "Q": 0}[freq]
        inside[q][place] = (d, v)
    out = {}

    def finished(q):
        start, end = bounds(q)
        if freq == "Q":
            return "complete" if inside.get(q) else "gap"
        if freq == "M":
            if (newest.year, newest.month) < (end.year, end.month):
                return "partial"
            return "complete" if len(inside.get(q, {})) == 3 else "gap"
        if freq == "W":
            if newest + timedelta(days=7) <= end:
                return "partial"
            wanted = sum((start + timedelta(days=i)).weekday() == newest.weekday() for i in range((end - start).days + 1))
            return "complete" if len(inside.get(q, {})) == wanted else "gap"
        while end.weekday() > 4:
            end -= timedelta(days=1)
        if newest < end:
            return "partial"
        return "complete" if min(inside[q]) <= 6 else "gap"

    def figure(values):
        if m["basis"] == "average":
            return sum(values) / len(values)
        return sum(values) if m["basis"] == "sum" else values[-1]

    def ordered(q):
        return [v for _, v in sorted(inside.get(q, {}).values())]

    def change(q, b):
        new, old = ordered(q), ordered(b)
        if not new or not old:
            return None
        full = finished(q) == finished(b) == "complete"
        if m["basis"] == "end":
            if finished(q) == "partial" and b == back(q, 4):       # the same month or date a year earlier
                if freq == "M":
                    old = [v[1] for p, v in inside[b].items() if p == max(inside[q])]
                else:
                    limit = max(inside[q])
                    old = [v[1] for p, v in sorted(inside[b].items()) if p <= limit]
                if not old:
                    return None
            elif freq == "M" and finished(b) == "gap" and max(inside[b]) % 3:
                return None
        elif not full:
            if freq == "M":
                same = [p for p in sorted(inside[q]) if (p - 1) % 3 in {(o - 1) % 3 for o in inside[b]}]
                new = [inside[q][p][1] for p in same]
                old = [v[1] for p, v in sorted(inside[b].items()) if (p - 1) % 3 in {(o - 1) % 3 for o in same}]
            elif freq == "W":              # n-th week with n-th week (no claims week is missing inside a quarter)
                n = min(len(new), len(old))
                new, old = new[:n], old[:n]
            elif freq == "D":
                if "gap" in (finished(q), finished(b)):
                    return None
                old = [v[1] for p, v in sorted(inside[b].items()) if p <= max(inside[q])]
            if not new or not old:
                return None
        a, z = figure(new), figure(old)
        if m["change"] == "pct":
            return (a - z) / z * 100 if z > 0 else None
        return a - z

    q, last = (oldest.year, (oldest.month + 2) // 3), (newest.year, (newest.month + 2) // 3)
    while q <= last:
        vals = ordered(q)
        out[f"{q[0]}Q{q[1]}"] = (figure(vals) if vals else None, finished(q),
                                 change(q, back(q, 1)) if m["qoq"] == "yes" else None, change(q, back(q, 4)))
        q = back(q, -1)
    return out


def main(path):
    file = defaultdict(dict)
    for r in rows(path):
        file[r["measure_id"]][r["quarter"]] = r
    checked, wrong, skipped, largest = 0, [], 0, 0.0
    settings = [m for m in rows(ROOT / "config" / "quarterly_measures.csv") if m["in_file"] == "yes"]
    if set(file) != {m["measure_id"] for m in settings}:
        wrong.append("the measures in the file and in the settings differ")
    for m in settings:
        mine, theirs = one_measure(m), file[m["measure_id"]]
        estimated = {q for q, r in theirs.items() if r["estimated_periods"] != "0"}
        for q in sorted(set(mine) | set(theirs)):
            if q in estimated:
                skipped += 1
                continue
            if q not in mine or q not in theirs:
                wrong.append(f"{m['measure_id']} {q}: in one calculation only")
                continue
            value, status, qoq, yoy = mine[q]
            if status != theirs[q]["status"]:
                wrong.append(f"{m['measure_id']} {q}: status {status} here, {theirs[q]['status']} in the file")
            for name, v in (("value", value), ("qoq_change", qoq), ("yoy_change", yoy)):
                there = theirs[q][name]
                checked += 1
                if (v is None) != (there == ""):
                    wrong.append(f"{m['measure_id']} {q} {name}: {v} here, {there or 'blank'} in the file")
                elif v is not None:
                    largest = max(largest, abs(v - float(there)))
                    if abs(v - float(there)) > 0.0001:
                        wrong.append(f"{m['measure_id']} {q} {name}: {v:.5f} here, {there} in the file")
    print(f"{checked:,} figures compared; largest difference {largest:.6f}; {len(wrong)} differ; "
          f"{skipped} quarters skipped (estimated weeks)")
    for w in wrong[:40]:
        print("  ", w)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
