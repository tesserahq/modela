"""
Database setup and the application's transaction boundary.

One execution (HTTP request, middleware lookup, background job) gets one
SQLAlchemy ``Session``. The session commits when the execution succeeds, rolls
back when an exception escapes, and closes. Repositories and commands never
end the transaction. The mechanics come from tessera_sdk
(docs/managed-transactions.md in tessera-sdk-py); this module wires them to
Modela's settings and re-exports them under the names the app imports.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Annotated

from fastapi import Depends
from app.config import get_settings
from tessera_sdk.infra import current_session, on_commit, savepoint
from tessera_sdk.infra.database import DatabaseManager
from tessera_sdk.server.dependencies import create_db_dependency
from sqlalchemy.orm import declarative_base
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session
from sqlalchemy.orm import with_loader_criteria

__all__ = [
    "Base",
    "DbSession",
    "SessionFactory",
    "ShortSessions",
    "SessionLocal",
    "current_session",
    "db_manager",
    "engine",
    "get_db",
    "get_session_scope",
    "on_commit",
    "savepoint",
    "session_scope",
    "use_utc_sessions",
]

Base = declarative_base()


@event.listens_for(Session, "do_orm_execute")
def _add_soft_delete_criteria(execute_state):
    """
    Automatically filter out soft-deleted records from all queries.
    """
    from app.models.mixins import SoftDeleteMixin

    skip_filter = execute_state.execution_options.get("skip_soft_delete_filter", False)
    if execute_state.is_select and not skip_filter:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                SoftDeleteMixin,
                lambda cls: cls.deleted_at.is_(None),
                include_aliases=True,
            )
        )


def use_utc_sessions(engine: Engine) -> None:
    """Open every connection of ``engine`` with its session time zone set to UTC.

    Timestamp columns have no time zone: Postgres converts the aware values the
    app writes to the session's time zone and drops the offset. Code that reads
    them expects UTC, so the server's default must not decide (#183). Apply it
    to every engine the app creates.
    """

    @event.listens_for(engine, "do_connect")
    def _set_utc(dialect, conn_rec, cargs, cparams):
        # A startup option costs no extra query, and a rollback can't undo it.
        # The last -c wins over one already in the URL.
        cparams["options"] = f"{cparams.get('options', '')} -c timezone=UTC".strip()


# Initialize database manager
settings = get_settings()
db_manager = DatabaseManager(
    database_url=settings.database_url,
    pool_size=settings.database_pool_size,
    max_overflow=settings.database_max_overflow,
    pool_timeout=settings.database_pool_timeout,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_use_lifo=True,
    application_name=settings.db_app_name,
    autoflush=True,
)

engine = db_manager.engine
use_utc_sessions(engine)
SessionLocal = db_manager.SessionLocal

# One managed session per execution: routes declare `db: DbSession`; the
# authentication middleware, tasks and other entry points use
# `with session_scope() as db:`.
get_db, DbSession = create_db_dependency(db_manager)
session_scope = db_manager.session_scope

SessionFactory = Callable[[], AbstractContextManager[Session]]


def get_session_scope() -> SessionFactory:
    """Hand a route the session factory instead of a request session.

    Async routes that await slow I/O (LLM calls, MCP servers) must not hold a
    pooled connection while they wait (linden-api SDD 0012). They declare
    ``sessions: ShortSessions`` and open short sessions in the threadpool
    around that I/O. Tests override this dependency.
    """
    return session_scope


ShortSessions = Annotated[SessionFactory, Depends(get_session_scope)]
