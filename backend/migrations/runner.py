from pathlib import Path

from alembic import context, op


def run_sql(name):
    source = (Path(__file__).parent / name).read_text(encoding="utf-8")
    # The SQL files also support psql. Alembic owns the outer transaction.
    sql = "\n".join(line for line in source.splitlines() if line.strip() not in {"BEGIN;", "COMMIT;"})
    if context.is_offline_mode():
        op.execute(sql)
    else:
        op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})
