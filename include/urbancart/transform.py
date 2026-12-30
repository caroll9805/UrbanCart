from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import parsing


@dataclass
class Batch:
    file_name: str
    rows: list[dict] = field(default_factory=list)
    rejects: list[tuple[int, str]] = field(default_factory=list)
    rows_read: int = 0
    duplicates: int = 0


def load_catalog(landing_dir) -> dict[str, str]:
    with open(Path(landing_dir) / "catalog" / "products.csv", newline="", encoding="utf-8") as f:
        return {r["sku"].strip().upper(): r["unit"].strip() for r in csv.DictReader(f)}


def read_sales_file(path, business_date: dt.date, catalog: dict[str, str]) -> Batch:
    path = Path(path)
    batch = Batch(file_name=path.name)
    seen = set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        header = f.readline()
        delimiter = ";" if ";" in header else ","
        f.seek(0)
        reader = csv.DictReader(f, delimiter=delimiter)
        reader.fieldnames = [name.strip().lower() for name in reader.fieldnames or []]
        for line in reader:
            batch.rows_read += 1
            line_number = reader.line_num
            row, reason = check_line(line, business_date, catalog)
            if reason:
                batch.rejects.append((line_number, reason))
            elif (row["receipt_id"], row["line_no"]) in seen:
                batch.duplicates += 1
            else:
                seen.add((row["receipt_id"], row["line_no"]))
                batch.rows.append(row)
    return batch


def check_line(line: dict, business_date: dt.date, catalog: dict[str, str]):
    def value(name):
        return line.get(name) or ""

    try:
        sold_at = parsing.parse_sold_at(value("sold_at"))
    except ValueError:
        return None, "BAD_TIMESTAMP"
    if parsing.business_date_of(sold_at) != business_date:
        return None, "WRONG_DATE"
    sku = "".join(value("sku").split()).upper()
    if sku not in catalog:
        return None, "UNKNOWN_SKU"
    try:
        qty = parsing.parse_qty(value("qty"), catalog[sku])
    except ValueError:
        return None, "BAD_QTY"
    try:
        unit_price = parsing.parse_price(value("unit_price"))
    except ValueError:
        return None, "BAD_PRICE"
    try:
        discount = parsing.parse_discount(value("discount"))
    except ValueError:
        return None, "BAD_DISCOUNT"

    amount = (qty * unit_price * (1 - discount)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    row = {
        "receipt_id": value("receipt_id").strip(),
        "line_no": int(value("line_no")),
        "sold_at": sold_at,
        "sku": sku,
        "qty": qty,
        "unit_price": unit_price,
        "discount": discount,
        "amount": amount,
        "payment": value("payment").strip().upper(),
    }
    return row, None
