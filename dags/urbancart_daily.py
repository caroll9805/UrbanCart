from __future__ import annotations

import datetime as dt

import pendulum
from airflow.sdk import DAG, Variable, task
from airflow.providers.standard.sensors.python import PythonSensor


def get_business_date(context) -> dt.date:
    logical_date = pendulum.instance(context["logical_date"]).in_timezone("Asia/Tashkent")
    return logical_date.date() - dt.timedelta(days=1)


def get_conn():
    from airflow.providers.postgres.hooks.postgres import PostgresHook

    return PostgresHook(postgres_conn_id="urbancart_dw").get_conn()


def landing_dir() -> str:
    return Variable.get("urbancart_landing_dir", default="/opt/airflow/data/landing")


def sales_are_ready(**context) -> bool:
    from urbancart import files

    min_share = float(Variable.get("urbancart_min_store_share", default="0.8"))
    return files.sales_ready(landing_dir(), get_business_date(context), min_share)


with DAG(
    dag_id="urbancart_daily",
    schedule="0 6 * * *",
    start_date=pendulum.datetime(2026, 12, 2, tz="Asia/Tashkent"),
    end_date=pendulum.datetime(2026, 12, 15, 6, tz="Asia/Tashkent"),
    catchup=True,
    max_active_runs=1,
    default_args={"owner": "data-team", "retries": 2, "retry_delay": dt.timedelta(minutes=5)},
    tags=["urbancart"],
):
    wait_for_sales = PythonSensor(
        task_id="wait_for_sales",
        python_callable=sales_are_ready,
        mode="reschedule",
        poke_interval=dt.timedelta(minutes=10),
        timeout=dt.timedelta(hours=3),
    )

    @task
    def create_tables():
        from urbancart import warehouse

        conn = get_conn()
        try:
            warehouse.create_tables(conn)
        finally:
            conn.close()

    @task
    def load_sales(**context):
        from urbancart import files, transform, warehouse

        day = get_business_date(context)
        expected = files.expected_stores(landing_dir(), day)
        found = files.list_sales_files(landing_dir(), day)
        catalog = transform.load_catalog(landing_dir())
        batches = {}
        for store_id, path in found.items():
            if store_id in expected:
                batches[store_id] = transform.read_sales_file(path, day, catalog)

        conn = get_conn()
        try:
            warehouse.load_sales(conn, day, batches)
        finally:
            conn.close()

        return {
            "business_date": day.isoformat(),
            "stores": len(batches),
            "rows_loaded": sum(len(b.rows) for b in batches.values()),
            "rows_rejected": sum(len(b.rejects) for b in batches.values()),
        }

    @task
    def check_quality(**context):
        from airflow.sdk.exceptions import AirflowFailException
        from urbancart import warehouse

        day = get_business_date(context)
        max_rate = float(Variable.get("urbancart_max_reject_rate", default="0.05"))
        conn = get_conn()
        try:
            problems = warehouse.check_quality(conn, day, max_rate)
        finally:
            conn.close()
        if problems:
            raise AirflowFailException(f"Quality check failed for {day}: {', '.join(problems)}")

    @task
    def build_daily_summary(**context):
        from urbancart import warehouse

        conn = get_conn()
        try:
            warehouse.build_daily_summary(conn, get_business_date(context))
        finally:
            conn.close()

    @task
    def write_report(**context):
        import json
        from pathlib import Path

        from urbancart import files, report

        day = get_business_date(context)
        expected = files.expected_stores(landing_dir(), day)
        found = files.list_sales_files(landing_dir(), day)
        conn = get_conn()
        try:
            data = report.build_report(conn, day, expected, found)
        finally:
            conn.close()

        reports_dir = Path(Variable.get("urbancart_reports_dir", default="/opt/airflow/reports"))
        reports_dir.mkdir(parents=True, exist_ok=True)
        path = reports_dir / f"{day.isoformat()}.json"
        path.write_text(json.dumps(data, indent=2))
        return str(path)

    load = load_sales()
    [wait_for_sales, create_tables()] >> load
    load >> check_quality() >> build_daily_summary() >> write_report()
