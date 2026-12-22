"""Usage limits: refuse a model call before it reaches the provider.

Which limits apply to a call (see ``app.models.usage_limit.UsageLimit``):

- the project's own row, or else the global default, counting the project's
  usage;
- the ModelConfig's row, if any, counting that ModelConfig's usage across all
  projects.

Token quotas and the monthly budget are checked against the usage log
(``completion_requests``), which is written by a Celery task just after each
provider request, so a burst of concurrent calls can overshoot a limit by the
calls already in flight. Requests per minute are counted in Redis per minute;
if Redis is unavailable, the rate limit is skipped (logged), while quotas and
budgets still hold.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

from fastapi.concurrency import run_in_threadpool
from redis import Redis
from redis.exceptions import RedisError
from tessera_sdk.config import get_settings as get_sdk_settings

from app.db import SessionFactory
from app.exceptions.usage_limit_exceeded_error import UsageLimitExceededError
from app.infra.logging_config import get_logger
from app.infra.metrics import record_usage_limit_rejection
from app.models.model_config import ModelConfig
from app.models.usage_limit import UsageLimit
from app.repositories.usage_limit_repository import (
    UsageLimitRepository,
    usage_since,
)

logger = get_logger()


class RequestCounter(Protocol):
    def hit(self, key: str, window_start: datetime) -> int:
        """Count one request for ``key`` in the minute starting at ``window_start``
        and return the minute's total."""


class RedisRequestCounter:
    def __init__(self, client: Redis | None = None) -> None:
        self._client = client

    def _redis(self) -> Redis:
        if self._client is None:
            self._client = Redis.from_url(
                get_sdk_settings().redis_connection_url,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
        return self._client

    def hit(self, key: str, window_start: datetime) -> int:
        redis_key = f"modela:rpm:{key}:{int(window_start.timestamp())}"
        pipeline = self._redis().pipeline()
        pipeline.incr(redis_key)
        pipeline.expire(redis_key, 120)
        count, _ = pipeline.execute()
        return int(count)


@dataclass(frozen=True)
class _RateCheck:
    scope: str
    key: str
    limit: int


def _windows(now: datetime) -> tuple[datetime, datetime, datetime]:
    """Naive UTC starts of the current minute, day and month."""
    now = now.astimezone(UTC).replace(tzinfo=None)
    minute = now.replace(second=0, microsecond=0)
    day = minute.replace(hour=0, minute=0)
    month = day.replace(day=1)
    return minute, day, month


def _next_month(month: datetime) -> datetime:
    return (month + timedelta(days=32)).replace(day=1)


def _utc(naive: datetime) -> datetime:
    return naive.replace(tzinfo=UTC)


class UsageLimitGuard:
    def __init__(
        self,
        sessions: SessionFactory,
        *,
        counter: RequestCounter | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._counter = counter or _default_counter
        self._now = now

    async def check(self, config: ModelConfig, project_id: str) -> None:
        """Raise ``UsageLimitExceededError`` if a limit for this call is used up."""
        try:
            minute, day, month = _windows(self._now())
            rate_checks = await run_in_threadpool(
                self._check_quotas, config, project_id, day, month
            )
            for check in rate_checks:
                await self._check_rate(check, minute)
        except UsageLimitExceededError as error:
            record_usage_limit_rejection(
                config, limit_type=error.limit_type, scope=error.scope
            )
            logger.info(
                "Usage limit reached",
                extra={
                    "config_slug": config.slug,
                    "project_id": project_id,
                    "limit_type": error.limit_type,
                    "scope": error.scope,
                },
            )
            raise

    def _check_quotas(
        self,
        config: ModelConfig,
        project_id: str,
        day: datetime,
        month: datetime,
    ) -> list[_RateCheck]:
        rate_checks: list[_RateCheck] = []
        with self._sessions() as db:
            repository = UsageLimitRepository(db)
            project_limit = repository.get_for_project(project_id)
            if project_limit is None:
                project_limit = repository.get_global()
            scoped = [
                ("project", project_limit, {"project_id": project_id}, project_id),
                (
                    "model_config",
                    repository.get_for_model_config(config.id),
                    {"model_config_slug": config.slug},
                    str(config.id),
                ),
            ]
            for scope, limit, counted, key in scoped:
                if limit is None:
                    continue
                _check_quota(db, scope, limit, counted, day, month)
                if limit.rpm_limit is not None:
                    rate_checks.append(
                        _RateCheck(scope, f"{scope}:{key}", limit.rpm_limit)
                    )
        return rate_checks

    async def _check_rate(self, check: _RateCheck, minute: datetime) -> None:
        try:
            count = await run_in_threadpool(self._counter.hit, check.key, minute)
        except RedisError:
            logger.warning(
                "Rate limit skipped: request counter unavailable",
                extra={"scope": check.scope},
                exc_info=True,
            )
            return
        if count > check.limit:
            raise UsageLimitExceededError(
                limit_type="rpm",
                scope=check.scope,
                limit=Decimal(check.limit),
                used=Decimal(count),
                reset_at=_utc(minute + timedelta(minutes=1)),
            )


def _check_quota(db, scope, limit: UsageLimit, counted, day, month) -> None:
    if limit.daily_token_limit is not None:
        used = usage_since(db, day, **counted).tokens
        if used >= limit.daily_token_limit:
            raise UsageLimitExceededError(
                limit_type="daily_tokens",
                scope=scope,
                limit=Decimal(limit.daily_token_limit),
                used=Decimal(used),
                reset_at=_utc(day + timedelta(days=1)),
            )
    if limit.monthly_token_limit is None and limit.monthly_budget_usd is None:
        return
    monthly = usage_since(db, month, **counted)
    if (
        limit.monthly_token_limit is not None
        and monthly.tokens >= limit.monthly_token_limit
    ):
        raise UsageLimitExceededError(
            limit_type="monthly_tokens",
            scope=scope,
            limit=Decimal(limit.monthly_token_limit),
            used=Decimal(monthly.tokens),
            reset_at=_utc(_next_month(month)),
        )
    if (
        limit.monthly_budget_usd is not None
        and monthly.cost_usd >= limit.monthly_budget_usd
    ):
        raise UsageLimitExceededError(
            limit_type="monthly_budget_usd",
            scope=scope,
            limit=Decimal(limit.monthly_budget_usd),
            used=monthly.cost_usd,
            reset_at=_utc(_next_month(month)),
        )


_default_counter = RedisRequestCounter()
