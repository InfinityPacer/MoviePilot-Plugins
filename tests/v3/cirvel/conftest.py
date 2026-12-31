"""
Cirvel 插件测试公共引导：把宿主 app.sdk.queries 接到隔离 SQLite，与生产启动一致。
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session", autouse=True)
def _wire_host_data_query_service():
    from app.application.query import DataQueryService, configure_data_query_service, reset_data_query_service
    from app.db.adapters.query import SqlAlchemyDataQueryAdapter
    from app.db.session import SessionFactory

    adapter = SqlAlchemyDataQueryAdapter(SessionFactory)
    configure_data_query_service(
        DataQueryService(subscriptions=adapter, histories=adapter, async_executor=None)  # type: ignore[arg-type]
    )
    yield
    reset_data_query_service()


@pytest.fixture(autouse=True)
def _clean_transfer_history():
    from sqlalchemy import delete, table
    from app.db.uow import run_sync_transaction

    th = table("transferhistory")
    msi = table("mediaserveritem")
    sub = table("subscribe")
    run_sync_transaction(lambda s: (s.execute(delete(th)), s.execute(delete(msi)), s.execute(delete(sub))))
    yield
