from __future__ import annotations

import csv
import datetime as dt
import re
from fractions import Fraction
from pathlib import Path

FILE_RE = re.compile(r"([a-z0-9]+)(?:_v([0-9]+))?\.csv", re.IGNORECASE)


def list_sales_files(landing_dir, business_date: dt.date) -> dict[str, Path]:
    folder = Path(landing_dir) / "sales" / business_date.isoformat()
    if not folder.is_dir():
        return {}

    best = {}
    for path in sorted(folder.iterdir()):
        m = FILE_RE.fullmatch(path.name)
        if m is None or not path.is_file() or path.stat().st_size == 0:
            continue
        store_id = m.group(1).upper()
        version = int(m.group(2)) if m.group(2) else 1
        if store_id not in best or version > best[store_id][0]:
            best[store_id] = (version, path)
    return {store_id: path for store_id, (version, path) in sorted(best.items())}


def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
    result = []
    with open(Path(landing_dir) / "stores.csv", newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            opened_on = dt.date.fromisoformat(row["opened_on"].strip())
            closed_on = (row.get("closed_on") or "").strip()
            if business_date < opened_on:
                continue
            if closed_on and business_date >= dt.date.fromisoformat(closed_on):
                continue
            result.append(row["store_id"].strip().upper())
    return sorted(result)


def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
    expected = expected_stores(landing_dir, business_date)
    if not expected:
        return True
    arrived = [s for s in list_sales_files(landing_dir, business_date) if s in expected]
    return Fraction(len(arrived), len(expected)) >= Fraction(str(min_share))
