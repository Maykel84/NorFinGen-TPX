#!/usr/bin/env python3
"""Extends src/norfingen/seed/fx_rates_nok.csv with the newest Norges Bank daily USD/NOK and EUR/NOK rates (round 4, step 5).

    python tools/update_fx_rates.py            # fetch from the day after the file's last row up to today, append, print what was added

Source: Norges Bank open data, dataset EXR (spot, 14:15 CET), https://data.norges-bank.no/api/data/EXR/B.USD.NOK.SP . Only appends: an existing
row is never changed, because every document already booked used the rate that was in the file when it was generated.
"""

from __future__ import annotations

import csv
import io
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "src" / "norfingen" / "seed" / "fx_rates_nok.csv"
URL = "https://data.norges-bank.no/api/data/EXR/B.{cur}.NOK.SP?format=csv&startPeriod={start}&endPeriod={end}&locale=en"


def fetch(currency: str, start: date, end: date) -> dict[str, str]:
    try:
        with urllib.request.urlopen(URL.format(cur=currency, start=start, end=end), timeout=60) as response:
            rows = list(csv.reader(io.StringIO(response.read().decode("utf-8")), delimiter=";"))
    except urllib.error.HTTPError as error:
        if error.code == 404:  # Norges Bank answers 404 "No data" when the range holds no business day (a weekend, a holiday)
            return {}
        raise
    header = rows[0]
    d, v = header.index("TIME_PERIOD"), header.index("OBS_VALUE")
    return {r[d]: r[v] for r in rows[1:] if r[v] not in ("", "NA")}


def main() -> int:
    last = date.fromisoformat(FILE.read_text(encoding="utf-8").strip().splitlines()[-1].split(",")[0])
    start, end = last + timedelta(days=1), date.today()
    if start > end:
        print("nothing to add")
        return 0
    usd, eur = fetch("USD", start, end), fetch("EUR", start, end)
    days = sorted(set(usd) & set(eur))
    if not days:
        print("nothing to add (no business day published since the last row)")
        return 0
    with FILE.open("a", encoding="utf-8") as handle:
        for day in days:
            handle.write(f"{day},{usd[day]},{eur[day]}\n")
    print(f"added {len(days)} business days: {days[0] if days else '-'} .. {days[-1] if days else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
