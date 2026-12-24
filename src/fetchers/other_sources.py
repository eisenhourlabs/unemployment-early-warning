"""
Runs the four fetchers for sources that are not on FRED. Each source is asked only when new figures are expected, and
at most once a day (a week after a refusal). No key needed. Always exits 0: these series never fail a refresh.

Run:  python src/fetchers/other_sources.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import census_ai  # noqa: E402
import fed_ebp  # noqa: E402
import nyfed_household_debt  # noqa: E402
import nyfed_recession  # noqa: E402
import other_common  # noqa: E402

SOURCES = [nyfed_recession, fed_ebp, census_ai, nyfed_household_debt]


def main() -> int:
    for source in SOURCES:
        other_common.run(source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
