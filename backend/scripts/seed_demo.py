import json
from sqlalchemy import func, select

from core.db import transaction
from domain.demo import FIXTURES


def _already_present(conn, table, row):
    if 'code' in row:
        return conn.scalar(select(table.c.code).where(table.c.code == row['code'])) is not None
    if {'trial', 'chip_no'}.issubset(row.keys()):
        return conn.scalar(select(table.c.id).where(
            table.c.trial == row['trial'], table.c.chip_no == row['chip_no'])) is not None
    return False


def seed():
    sizes = {}
    with transaction() as conn:
        for table, rows in FIXTURES:
            for row in rows:
                if not _already_present(conn, table, row):
                    conn.execute(table.insert().values(**row))
            sizes[table.name] = conn.scalar(select(func.count()).select_from(table))
    return sizes

if __name__ == '__main__':
    print(json.dumps(seed(), ensure_ascii=False, sort_keys=True))
