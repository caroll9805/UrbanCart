from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path


def build_report(conn, business_date: dt.date, expected: list[str], files: dict) -> dict:
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT store_id, rows_loaded, rows_rejected, duplicates FROM urbancart.load_audit"
                        " WHERE business_date = %s", (business_date,))
            audit = cur.fetchall()
            cur.execute("SELECT reason, COUNT(*) FROM urbancart.rejects WHERE business_date = %s"
                        " GROUP BY reason", (business_date,))
            reasons = cur.fetchall()
            cur.execute("SELECT COALESCE(SUM(net_amount), 0) FROM urbancart.daily_store_sales"
                        " WHERE business_date = %s", (business_date,))
            net_amount = cur.fetchone()[0]
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    loaded = sorted(row[0] for row in audit)
    return {
        "business_date": business_date.isoformat(),
        "expected_stores": sorted(expected),
        "loaded_stores": loaded,
        "missing_stores": sorted(s for s in expected if s not in loaded),
        "ignored_files": sorted(Path(p).name for s, p in files.items() if s not in expected),
        "rows_loaded": sum(row[1] for row in audit),
        "rows_rejected": sum(row[2] for row in audit),
        "duplicates": sum(row[3] for row in audit),
        "rejects_by_reason": {reason: count for reason, count in sorted(reasons)},
        "net_amount": str(Decimal(net_amount).quantize(Decimal("0.01"))),
    }
