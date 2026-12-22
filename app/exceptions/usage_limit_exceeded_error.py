from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass
class UsageLimitExceededError(Exception):
    """A call was refused before reaching the provider: a limit is used up.

    ``limit_type`` "rpm" answers 429; a token quota or budget answers 402.
    ``scope`` is what the limit counts: "project" or "model_config".
    """

    limit_type: str
    scope: str
    limit: Decimal
    used: Decimal
    reset_at: datetime

    def __str__(self) -> str:
        return _MESSAGES[self.limit_type].format(scope=self.scope.replace("_", " "))

    @property
    def is_rate_limit(self) -> bool:
        return self.limit_type == "rpm"


_MESSAGES = {
    "rpm": "Rate limit exceeded: too many requests per minute for this {scope}.",
    "daily_tokens": "Daily token limit exceeded for this {scope}.",
    "monthly_tokens": "Monthly token limit exceeded for this {scope}.",
    "monthly_budget_usd": "Monthly budget exhausted for this {scope}.",
}
