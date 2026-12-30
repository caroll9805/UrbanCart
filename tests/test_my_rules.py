import datetime as dt
import os
from decimal import Decimal

import pytest

from urbancart import files, parsing, report, transform, warehouse

D = dt.date.fromisoformat
CATALOG = {"SKU-1": "pcs", "SKU-2": "kg"}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_landing(tmp_path):
    write(tmp_path / "stores.csv",
          "store_id,name,city,opened_on,closed_on\n"
          "S01,A,Tashkent,2024-01-01,\n"
          "S02,B,Tashkent,2026-12-05,\n"
          "S03,C,Tashkent,2024-01-01,2026-12-05\n")
    return tmp_path


def test_files_versions_part_empty_and_case(tmp_path):
    day = tmp_path / "sales" / "2026-12-05"
    write(day / "S01.csv", "h\n")
    write(day / "S01_v2.csv", "h\n")
    write(day / "S01_v10.csv", "h\n")
    write(day / "S02_v3.csv.part", "h\n")
    write(day / "S02.csv", "h\n")
    write(day / "S03.csv", "")
    write(day / "s05.csv", "h\n")
    write(day / "README.txt", "hello")
    write(day / ".DS_Store", "x")
    found = files.list_sales_files(tmp_path, D("2026-12-05"))
    assert found["S01"].name == "S01_v10.csv"
    assert found["S02"].name == "S02.csv"
    assert "S03" not in found
    assert found["S05"].name == "s05.csv"
    assert sorted(found) == ["S01", "S02", "S05"]
    assert files.list_sales_files(tmp_path, D("2026-12-06")) == {}


def test_expected_stores_open_and_close_days(tmp_path):
    landing = make_landing(tmp_path)
    assert files.expected_stores(landing, D("2026-12-04")) == ["S01", "S03"]
    assert files.expected_stores(landing, D("2026-12-05")) == ["S01", "S02"]


def test_sales_ready_counts_only_expected(tmp_path):
    landing = make_landing(tmp_path)
    day = landing / "sales" / "2026-12-05"
    write(day / "S01.csv", "h\n")
    write(day / "S03.csv", "h\n")
    assert files.sales_ready(landing, D("2026-12-05"), 0.5) is True
    assert files.sales_ready(landing, D("2026-12-05"), 0.51) is False
    assert files.sales_ready(landing, D("2020-01-01"), 1.0) is True


def test_sold_at_time_zones():
    want = dt.datetime(2026, 12, 5, 14, 40, 47, tzinfo=parsing.TZ)
    assert parsing.parse_sold_at("2026-12-05T14:40:47+05:00") == want
    assert parsing.parse_sold_at("2026-12-05T11:40:47+02:00") == want
    assert parsing.parse_sold_at("2026-12-05T09:40:47Z").tzinfo == parsing.TZ
    for bad in ["", "yesterday", "2026-13-05 10:00:00", "2026/12/05 10:00:00", "5.12.2026 10:00:00"]:
        with pytest.raises(ValueError):
            parsing.parse_sold_at(bad)


def test_business_day_04_rule():
    assert parsing.business_date_of(parsing.parse_sold_at("2026-12-06 03:59:59")) == D("2026-12-05")
    assert parsing.business_date_of(parsing.parse_sold_at("2026-12-05T22:59:59Z")) == D("2026-12-05")
    assert parsing.business_date_of(parsing.parse_sold_at("2026-12-05T23:00:00Z")) == D("2026-12-06")


def test_numbers_rules():
    assert parsing.parse_decimal("-2") == Decimal("-2")
    assert parsing.parse_decimal("12,50") == Decimal("12.50")
    for bad in ["", "-", "abc", "1 000", "1,000.5", "+5", ".5", "5.", " 5"]:
        with pytest.raises(ValueError):
            parsing.parse_decimal(bad)
    assert parsing.parse_qty("-2", "pcs") == Decimal("-2")
    assert parsing.parse_qty("0,848", "kg") == Decimal("0.848")
    for text, unit in [("0", "kg"), ("1.5", "pcs"), ("x", "kg")]:
        with pytest.raises(ValueError):
            parsing.parse_qty(text, unit)
    with pytest.raises(ValueError):
        parsing.parse_price("-1")
    assert parsing.parse_discount("0,15") == Decimal("0.15")
    assert parsing.parse_discount("0") == 0
    for bad in ["1", "1.5", "-0.1", "120%", "100%", "abc"]:
        with pytest.raises(ValueError):
            parsing.parse_discount(bad)


def test_read_file_rejects_order_duplicates_amount(tmp_path):
    path = write(tmp_path / "S01_v2.csv",
                 "sold_at,receipt_id,line_no,cashier_id,sku,qty,unit_price,discount,payment\n"
                 "2026-12-04T10:00:00+05:00,R1,1,C1,SKU-1,1,100,,cash\n"
                 "bad,R2,1,C1,NOPE,0,0,2,cash\n"
                 "2026-12-05 10:00:00,R3,1,C1,NOPE,0,0,2,cash\n"
                 "2026-12-05 10:00:00,R3,2,C1, sku-1 ,1.5,0,2,cash\n"
                 "2026-12-05 10:00:00,R3,3,C1,SKU-1,2,0,2,cash\n"
                 "2026-12-05 10:00:00,R3,4,C1,SKU-1,2,100,2,cash\n"
                 "2026-12-05 10:00:00,R4,1,C1, sku-1 ,3,333.33,15%,click\n"
                 "2026-12-05 10:00:00,R4,1,C1,SKU-1,3,333.33,15%,click\n"
                 "2026-12-06 02:00:00,R5,1,C1,SKU-2,\"0,5\",10.01,,cash\n"
                 "2026-12-05 11:00:00,R5R,1,C1,SKU-1,-1,100,0.1,cash\n")
    b = transform.read_sales_file(path, D("2026-12-05"), CATALOG)
    assert b.file_name == "S01_v2.csv"
    assert b.rejects == [(2, "WRONG_DATE"), (3, "BAD_TIMESTAMP"), (4, "UNKNOWN_SKU"), (5, "BAD_QTY"),
                         (6, "BAD_PRICE"), (7, "BAD_DISCOUNT")]
    assert b.duplicates == 1
    assert b.rows_read == 10
    assert [(r["receipt_id"], r["line_no"]) for r in b.rows] == [("R4", 1), ("R5", 1), ("R5R", 1)]
    assert b.rows[0]["sku"] == "SKU-1"
    assert b.rows[0]["payment"] == "CLICK"
    assert b.rows[0]["amount"] == Decimal("849.99")
    assert b.rows[1]["amount"] == Decimal("5.01")
    assert b.rows[2]["amount"] == Decimal("-90.00")


def test_read_eu_file_and_header_only(tmp_path):
    path = write(tmp_path / "S07.csv",
                 "receipt_id;line_no;sold_at;sku;qty;unit_price;discount;payment\n"
                 "R1;1;05.12.2026 14:40:47;SKU-2;0,848;43500;0,05;CARD\n")
    b = transform.read_sales_file(path, D("2026-12-05"), CATALOG)
    assert b.rows[0]["qty"] == Decimal("0.848")
    assert b.rows[0]["amount"] == Decimal("35043.60")
    empty = write(tmp_path / "S08.csv", "receipt_id,line_no,sold_at,sku,qty,unit_price,discount,payment\n")
    b = transform.read_sales_file(empty, D("2026-12-05"), CATALOG)
    assert (b.rows, b.rejects, b.rows_read, b.duplicates) == ([], [], 0, 0)


DSN = os.environ.get("URBANCART_TEST_DSN")


def batch(name, rows_read, rows, rejects=(), duplicates=0):
    return transform.Batch(file_name=name, rows=rows, rejects=list(rejects), rows_read=rows_read,
                           duplicates=duplicates)


def line(receipt_id, line_no, qty, amount):
    return {"receipt_id": receipt_id, "line_no": line_no,
            "sold_at": dt.datetime(2026, 12, 5, 12, 0, tzinfo=parsing.TZ), "sku": "SKU-1",
            "qty": Decimal(qty), "unit_price": Decimal("10"), "discount": Decimal("0"),
            "amount": Decimal(amount), "payment": "CASH"}


@pytest.mark.skipif(not DSN, reason="set URBANCART_TEST_DSN to run the database tests")
def test_warehouse_day_mart_quality_report():
    import psycopg2
    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS urbancart CASCADE")
    conn.commit()
    warehouse.create_tables(conn)
    day, other = D("2026-12-05"), D("2026-12-04")

    assert warehouse.check_quality(conn, day, 0.05) == ["NO_DATA"]
    warehouse.load_sales(conn, other, {"S01": batch("S01.csv", 1, [line("X", 1, "1", "10")])})
    first = {"S01": batch("S01.csv", 3, [line("A", 1, "1", "10")], [(3, "BAD_QTY")], 1)}
    warehouse.load_sales(conn, day, first)
    second = {
        "S01": batch("S01_v2.csv", 20, [line("A", 1, "2", "20"), line("A", 2, "1.5", "15"),
                                        line("B", 1, "1", "10"), line("AR", 1, "-1", "-10")],
                     [(5, "BAD_PRICE")], 0),
        "S02": batch("S02.csv", 0, []),
        "S03": batch("S03.csv", 10, [line("C", 1, "1", "10")], [(2, "BAD_QTY"), (3, "UNKNOWN_SKU")]),
    }
    warehouse.load_sales(conn, day, second)
    warehouse.load_sales(conn, day, second)

    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM urbancart.sales_lines WHERE business_date = %s", (day,))
        assert cur.fetchone()[0] == 5
        cur.execute("SELECT count(*) FROM urbancart.sales_lines WHERE business_date = %s", (other,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT store_id, file_name, rows_read, rows_loaded, rows_rejected, duplicates"
                    " FROM urbancart.load_audit WHERE business_date = %s ORDER BY 1", (day,))
        assert cur.fetchall() == [("S01", "S01_v2.csv", 20, 4, 1, 0), ("S02", "S02.csv", 0, 0, 0, 0),
                                  ("S03", "S03.csv", 10, 1, 2, 0)]

    assert warehouse.check_quality(conn, day, 0.05) == ["HIGH_REJECTS:S03"]
    assert warehouse.check_quality(conn, day, 0.2) == []

    warehouse.build_daily_summary(conn, day)
    warehouse.build_daily_summary(conn, day)
    with conn.cursor() as cur:
        cur.execute("SELECT store_id, receipts, items, gross_amount, refunds_amount, net_amount"
                    " FROM urbancart.daily_store_sales WHERE business_date = %s ORDER BY 1", (day,))
        assert cur.fetchall() == [("S01", 2, Decimal("4.5"), Decimal("45"), Decimal("10"), Decimal("35")),
                                  ("S02", 0, 0, 0, 0, 0),
                                  ("S03", 1, 1, 10, 0, 10)]

    found = {"S01": "x/S01_v2.csv", "S02": "x/S02.csv", "S03": "x/S03.csv", "S09": "x/S09.csv"}
    rep = report.build_report(conn, day, ["S04", "S01", "S02", "S03"], found)
    assert rep == {
        "business_date": "2026-12-05",
        "expected_stores": ["S01", "S02", "S03", "S04"],
        "loaded_stores": ["S01", "S02", "S03"],
        "missing_stores": ["S04"],
        "ignored_files": ["S09.csv"],
        "rows_loaded": 5,
        "rows_rejected": 3,
        "duplicates": 0,
        "rejects_by_reason": {"BAD_PRICE": 1, "BAD_QTY": 1, "UNKNOWN_SKU": 1},
        "net_amount": "45.00",
    }
    conn.close()


@pytest.mark.skipif(not DSN, reason="set URBANCART_TEST_DSN to run the database tests")
def test_load_sales_failure_keeps_old_state():
    import psycopg2
    conn = psycopg2.connect(DSN)
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS urbancart CASCADE")
    conn.commit()
    warehouse.create_tables(conn)
    day = D("2026-12-05")
    warehouse.load_sales(conn, day, {"S01": batch("S01.csv", 1, [line("A", 1, "1", "10")])})
    broken = {"S01": batch("S01.csv", 2, [line("A", 1, "1", "10"), line("A", 1, "1", "10")])}
    with pytest.raises(psycopg2.Error):
        warehouse.load_sales(conn, day, broken)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM urbancart.sales_lines WHERE business_date = %s", (day,))
        assert cur.fetchone()[0] == 1
    conn.close()
