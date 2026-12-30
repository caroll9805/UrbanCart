from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Tashkent")

NUMBER_RE = re.compile(r"-?[0-9]+([.,][0-9]+)?")
ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-][0-9]{2}:[0-9]{2})?")
EU_RE = re.compile(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}")


def parse_sold_at(text: str) -> dt.datetime:
    text = text.strip()
    if ISO_RE.fullmatch(text):
        ts = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    elif EU_RE.fullmatch(text):
        ts = dt.datetime.strptime(text, "%d.%m.%Y %H:%M:%S")
    else:
        raise ValueError(f"bad timestamp: {text!r}")
    if ts.tzinfo is None:
        return ts.replace(tzinfo=TZ)
    return ts.astimezone(TZ)


def business_date_of(ts: dt.datetime) -> dt.date:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=TZ)
    return (ts.astimezone(TZ) - dt.timedelta(hours=4)).date()


def parse_decimal(text: str) -> Decimal:
    if not NUMBER_RE.fullmatch(text):
        raise ValueError(f"not a number: {text!r}")
    return Decimal(text.replace(",", "."))


def parse_qty(text: str, unit: str) -> Decimal:
    qty = parse_decimal(text)
    if qty == 0:
        raise ValueError("qty is 0")
    if unit == "pcs" and qty != qty.to_integral_value():
        raise ValueError(f"pcs qty must be whole: {text!r}")
    return qty


def parse_price(text: str) -> Decimal:
    price = parse_decimal(text)
    if price <= 0:
        raise ValueError(f"price must be > 0: {text!r}")
    return price


def parse_discount(text: str) -> Decimal:
    if text.strip() == "":
        return Decimal("0")
    if text.endswith("%"):
        discount = parse_decimal(text[:-1]) / 100
    else:
        discount = parse_decimal(text)
    if discount < 0 or discount >= 1:
        raise ValueError(f"discount out of range: {text!r}")
    return discount
