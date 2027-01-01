"""Timestamps stay in UTC on a database whose default time zone is not (#183)."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app import db as app_db
from app.config import get_settings
from app.db import use_utc_sessions
from app.models.completion_request import CompletionRequest
from app.repositories.completion_request_repository import CompletionRequestRepository
from app.repositories.usage_limit_repository import usage_since

LAST_HOUR_OF_2026 = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
FIRST_HOUR_OF_2027 = datetime(2027, 1, 1, 0, 30, tzinfo=timezone.utc)


@pytest.fixture(params=["Asia/Tokyo", "America/Los_Angeles"])
def database_time_zone(engine, request):
    """Give the test database a default time zone east, then west, of UTC."""
    name = engine.dialect.identifier_preparer.quote(engine.url.database)
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(
            text(f"ALTER DATABASE {name} SET timezone TO '{request.param}'")
        )
        try:
            yield request.param
        finally:
            connection.execute(text(f"ALTER DATABASE {name} RESET timezone"))
    admin.dispose()


@pytest.fixture
def session(database_time_zone):
    """A session on a new connection, so the database's default applies to it."""
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        # Without this, the tests below would pass whatever the app does.
        assert connection.scalar(text("SHOW timezone")) == database_time_zone
    engine.dispose()

    use_utc_sessions(engine)
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


def _log_request(session: Session, project_id: str, at: datetime, cost: str) -> None:
    session.add(
        CompletionRequest(
            request_id=str(uuid4()),
            project_id=project_id,
            provider="openai",
            model="gpt-6-luna",
            input_tokens=10,
            output_tokens=5,
            latency_ms=100,
            cost_estimate_usd=Decimal(cost),
            finish_reason="stop",
            created_at=at,
        )
    )
    session.flush()


@pytest.fixture
def project_id(session) -> str:
    """A project with one request on each side of midnight UTC on New Year."""
    project_id = str(uuid4())
    _log_request(session, project_id, LAST_HOUR_OF_2026, "1.00")
    _log_request(session, project_id, FIRST_HOUR_OF_2027, "2.00")
    return project_id


def test_usage_limits_count_from_midnight_utc(session, project_id):
    # Naive UTC, as app.services.usage_limits builds its windows.
    usage = usage_since(session, datetime(2027, 1, 1), project_id=project_id)

    assert usage.cost_usd == Decimal("2.00")
    assert usage.tokens == 15


@pytest.mark.parametrize(
    ("dates", "expected"),
    [
        ({"end_date": date(2026, 12, 31)}, Decimal("1.00")),
        ({"start_date": date(2027, 1, 1)}, Decimal("2.00")),
    ],
)
def test_cost_dates_are_utc_days(session, project_id, dates, expected):
    query = CompletionRequestRepository(session).cost_summary_query(
        "provider", project_id=project_id, **dates
    )

    assert [row.total_cost_usd for row in session.execute(query)] == [expected]


def test_timestamps_are_stored_in_utc(session, project_id):
    stored = session.scalars(
        text(
            "SELECT created_at FROM completion_requests "
            "WHERE project_id = :project_id ORDER BY created_at"
        ),
        {"project_id": project_id},
    ).all()

    assert stored == [
        LAST_HOUR_OF_2026.replace(tzinfo=None),
        FIRST_HOUR_OF_2027.replace(tzinfo=None),
    ]


def test_the_app_engine_uses_utc_after_a_rollback(database_time_zone):
    app_db.engine.dispose()  # connections opened before the default changed
    with app_db.engine.connect() as connection:
        assert connection.scalar(text("SHOW timezone")) == "UTC"
        connection.rollback()
        assert connection.scalar(text("SHOW timezone")) == "UTC"


def test_options_already_in_the_url_are_kept(engine):
    url = engine.url.update_query_dict(
        {"options": "-c statement_timeout=12345 -c timezone=Asia/Tokyo"}
    )
    other = create_engine(url)
    use_utc_sessions(other)
    with other.connect() as connection:
        assert connection.scalar(text("SHOW timezone")) == "UTC"
        assert connection.scalar(text("SHOW statement_timeout")) == "12345ms"
    other.dispose()
