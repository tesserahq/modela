from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from prometheus_client import REGISTRY
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.orm import Session

from app.exceptions.usage_limit_exceeded_error import UsageLimitExceededError
from app.models.completion_request import CompletionRequest
from app.models.usage_limit import UsageLimit
from app.repositories.model_config_repository import ModelConfigRepository
from app.services.usage_limits import UsageLimitGuard

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 12, 22, 10, 30, 15, tzinfo=UTC)


class FakeCounter:
    def __init__(self, count: int = 1, error: Exception | None = None):
        self.count = count
        self.error = error
        self.hits: list[tuple[str, datetime]] = []

    def hit(self, key, window_start):
        self.hits.append((key, window_start))
        if self.error:
            raise self.error
        return self.count


@pytest.fixture
def config(db: Session):
    return ModelConfigRepository(db).create(
        {
            "slug": "limits-test",
            "name": "Limits test",
            "provider": "openai",
            "model": "gpt-4o",
        }
    )


@pytest.fixture
def other_config(db: Session):
    return ModelConfigRepository(db).create(
        {
            "slug": "limits-other",
            "name": "Limits other",
            "provider": "openai",
            "model": "gpt-4o",
        }
    )


def _limit(db: Session, **fields) -> UsageLimit:
    record = UsageLimit(**fields)
    db.add(record)
    db.flush()
    return record


def _usage(
    db: Session,
    *,
    project_id: str = "p1",
    slug: str = "limits-test",
    tokens: int = 0,
    cost: str = "0",
    at: datetime = NOW,
) -> None:
    db.add(
        CompletionRequest(
            request_id="r",
            project_id=project_id,
            model_config_slug=slug,
            provider="openai",
            model="gpt-4o",
            input_tokens=tokens,
            output_tokens=0,
            cost_estimate_usd=Decimal(cost),
            created_at=at.replace(tzinfo=None),
        )
    )
    db.flush()


@pytest.fixture
def sessions(db: Session):
    """Hands the guard the test session itself, so it sees unflushed fixture
    data and nothing commits."""

    @contextmanager
    def scope():
        yield db

    return scope


def _guard(sessions, counter=None):
    return UsageLimitGuard(sessions, counter=counter or FakeCounter(), now=lambda: NOW)


async def _rejection(guard, config, project_id="p1") -> UsageLimitExceededError:
    with pytest.raises(UsageLimitExceededError) as caught:
        await guard.check(config, project_id)
    return caught.value


async def test_no_limits_allows_the_call_without_counting(sessions, config):
    counter = FakeCounter()

    await _guard(sessions, counter).check(config, "p1")

    assert counter.hits == []


async def test_global_default_counts_each_project_separately(db, sessions, config):
    _limit(db, scope="global", daily_token_limit=100)
    _usage(db, project_id="p1", tokens=100)

    error = await _rejection(_guard(sessions), config, "p1")
    await _guard(sessions).check(config, "p2")

    assert error.limit_type == "daily_tokens"
    assert error.scope == "project"
    assert error.limit == 100
    assert error.used == 100
    assert error.reset_at == datetime(2026, 12, 23, tzinfo=UTC)


async def test_project_row_replaces_the_global_default(db, sessions, config):
    _limit(db, scope="global", daily_token_limit=10)
    _limit(db, scope="project", project_id="p1", daily_token_limit=1000)
    _usage(db, project_id="p1", tokens=500)

    await _guard(sessions).check(config, "p1")


async def test_usage_before_the_window_is_not_counted(db, sessions, config):
    _limit(db, scope="global", daily_token_limit=100, monthly_token_limit=150)
    _usage(db, tokens=120, at=datetime(2026, 12, 21, 23, 59, tzinfo=UTC))
    _usage(db, tokens=500, at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC))

    await _guard(sessions).check(config, "p1")

    _usage(db, tokens=40)
    error = await _rejection(_guard(sessions), config)
    assert error.limit_type == "monthly_tokens"
    assert error.used == 160
    assert error.reset_at == datetime(2027, 1, 1, tzinfo=UTC)


async def test_model_config_budget_counts_all_projects(
    db, sessions, config, other_config
):
    _limit(db, scope="model_config", model_config_id=config.id, monthly_budget_usd=5)
    _usage(db, project_id="p1", cost="3")
    _usage(db, project_id="p2", cost="2.5")
    _usage(db, project_id="p2", slug="limits-other", cost="100")

    error = await _rejection(_guard(sessions), config, "p3")
    await _guard(sessions).check(other_config, "p3")

    assert error.limit_type == "monthly_budget_usd"
    assert error.scope == "model_config"
    assert error.limit == Decimal("5.00")
    assert error.used == Decimal("5.5")
    assert str(error) == "Monthly budget exhausted for this model config."


async def test_deleted_limits_do_not_apply(db, sessions, config):
    _limit(db, scope="global", daily_token_limit=1, deleted_at=NOW.replace(tzinfo=None))
    _usage(db, tokens=10)

    await _guard(sessions).check(config, "p1")


async def test_rate_limit_counts_per_minute(db, sessions, config):
    _limit(db, scope="project", project_id="p1", rpm_limit=2)
    _limit(db, scope="model_config", model_config_id=config.id, rpm_limit=10)
    counter = FakeCounter(count=2)

    await _guard(sessions, counter).check(config, "p1")

    minute = datetime(2026, 12, 22, 10, 30)
    assert counter.hits == [
        ("project:p1", minute),
        (f"model_config:{config.id}", minute),
    ]

    error = await _rejection(_guard(sessions, FakeCounter(count=3)), config)
    assert error.limit_type == "rpm"
    assert error.is_rate_limit
    assert error.reset_at == datetime(2026, 12, 22, 10, 31, tzinfo=UTC)


async def test_rate_limit_is_skipped_when_redis_is_down(db, sessions, config):
    _limit(db, scope="global", rpm_limit=1)
    counter = FakeCounter(error=RedisConnectionError("down"))

    await _guard(sessions, counter).check(config, "p1")

    assert len(counter.hits) == 1


async def test_a_quota_refusal_does_not_count_a_request(db, sessions, config):
    _limit(db, scope="global", rpm_limit=5, daily_token_limit=1)
    _usage(db, tokens=1)
    counter = FakeCounter()

    await _rejection(_guard(sessions, counter), config)

    assert counter.hits == []


async def test_rejections_are_counted_in_metrics(db, sessions, config):
    labels = {
        "slug": "limits-test",
        "provider": "openai",
        "model": "gpt-4o",
        "limit_type": "daily_tokens",
        "scope": "project",
    }
    metric = "modela_usage_limit_rejections_total"
    before = REGISTRY.get_sample_value(metric, labels) or 0
    _limit(db, scope="global", daily_token_limit=1)
    _usage(db, tokens=1)

    await _rejection(_guard(sessions), config)

    assert REGISTRY.get_sample_value(metric, labels) == before + 1
