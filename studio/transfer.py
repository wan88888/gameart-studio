"""Copy an offline, upgraded SQLite index to an empty PostgreSQL database."""

import database
import server
from sqlalchemy import func, select


def transfer(root):
    sqlite = root / "studio.sqlite"
    if not sqlite.is_file():
        raise ValueError("找不到工作区的 studio.sqlite")
    target = database.database(root)
    if target.dialect.name != "postgresql":
        raise ValueError("请设置目标 PostgreSQL 的 STUDIO_DATABASE_URL")
    source = database.engine(f"sqlite:///{sqlite}")
    database.migrate(root)
    tables = [
        database.projects,
        database.assets,
        database.jobs,
        database.preferences,
        database.users,
        database.providers,
        database.presets,
        database.reviews,
        database.mix_keys,
        database.deliveries,
    ]
    with source.connect() as src, target.begin() as dest:
        version = dest.exec_driver_sql("select version_num from alembic_version").scalar_one()
        if src.exec_driver_sql("select version_num from alembic_version").scalar_one() != version:
            raise ValueError("请先启动本机工作台完成 SQLite 升级，再停服迁移")
        if src.scalar(
            select(database.jobs.c.id).where(database.jobs.c.status.in_(("queued", "running"))).limit(1)
        ):
            raise ValueError("存在待处理任务，请先清空队列")
        for table in tables:
            count = dest.scalar(select(func.count()).select_from(table))
            if count != int(table is database.projects):
                raise ValueError("目标库已有数据，迁移已取消")
        if dest.scalar(select(database.projects.c.id)) != "default":
            raise ValueError("目标项目并非初始状态")
        dest.execute(database.projects.delete())
        totals = {}
        for table in tables:
            rows = src.execute(select(table)).mappings()
            total = 0
            for part in rows.partitions(200):
                dest.execute(table.insert(), [dict(row) for row in part])
                total += len(part)
            if dest.scalar(select(func.count()).select_from(table)) != total:
                raise ValueError("迁移数量不一致，已回滚")
            totals[table.name] = total
    return totals


if __name__ == "__main__":
    print(transfer(server.DATA))
