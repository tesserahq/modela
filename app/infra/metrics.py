"""Prometheus metrics for model calls, labeled by ModelConfig slug, provider and model.

Cost and usage per project or user stay in Postgres (``completion_requests``):
these metrics carry only low-cardinality labels so Grafana and Alertmanager can
watch spend, failures and latency per ModelConfig.

Two levels are counted:

- a **provider request** is one call to the provider. A completion can make
  several (output retries, tool calls), and each one is billed, so tokens,
  cost, latency and provider errors are counted per provider request;
- a **completion** is one run for a caller, counted once by its outcome.
"""

from enum import StrEnum

import httpx2
from prometheus_client import Counter, Histogram
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
)

from app.models.model_config import ModelConfig
from app.services.pricing import estimate_cost

LABELS = ("slug", "provider", "model")


class CompletionOutcome(StrEnum):
    SUCCESS = "success"
    # The provider answered, but not in the requested output schema.
    SCHEMA_FAILURE = "schema_failure"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_ERROR = "provider_error"
    # Anything else, such as a failing tool. A stream the caller abandons is not counted.
    ERROR = "error"


class ProviderErrorType(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    CLIENT_ERROR = "client_error"
    CONNECTION = "connection"


COMPLETIONS = Counter(
    "modela_completions",
    "Completions run for callers, by outcome.",
    [*LABELS, "outcome"],
)
PROVIDER_REQUESTS = Counter(
    "modela_provider_requests",
    "Requests sent to the provider; a completion can make several.",
    LABELS,
)
PROVIDER_ERRORS = Counter(
    "modela_provider_errors",
    "Provider requests that failed, by error type.",
    [*LABELS, "error_type"],
)
TOKENS = Counter(
    "modela_tokens",
    "Tokens billed by the provider, by direction (input or output).",
    [*LABELS, "direction"],
)
COST_USD = Counter(
    "modela_cost_usd",
    "Estimated provider cost in US dollars, from published prices.",
    LABELS,
)
PROVIDER_LATENCY = Histogram(
    "modela_provider_request_duration_seconds",
    "Duration of one provider request, including a whole streamed response.",
    LABELS,
    buckets=(0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300),
)


def _labels(config: ModelConfig) -> dict[str, str]:
    return {
        "slug": config.slug,
        "provider": config.provider,
        "model": config.model,
    }


def record_provider_request(
    config: ModelConfig, *, input_tokens: int, output_tokens: int, seconds: float
) -> None:
    labels = _labels(config)
    PROVIDER_REQUESTS.labels(**labels).inc()
    TOKENS.labels(**labels, direction="input").inc(input_tokens)
    TOKENS.labels(**labels, direction="output").inc(output_tokens)
    PROVIDER_LATENCY.labels(**labels).observe(seconds)
    cost = estimate_cost(config.provider, config.model, input_tokens, output_tokens)
    COST_USD.labels(**labels).inc(float(cost))


def provider_error_type(error: BaseException) -> ProviderErrorType:
    if isinstance(error, ModelHTTPError):
        if error.status_code in (408, 504):
            return ProviderErrorType.TIMEOUT
        if error.status_code == 429:
            return ProviderErrorType.RATE_LIMITED
        if error.status_code >= 500:
            return ProviderErrorType.SERVER_ERROR
        return ProviderErrorType.CLIENT_ERROR
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, (httpx2.TimeoutException, TimeoutError)):
            return ProviderErrorType.TIMEOUT
        cause = cause.__cause__
    return ProviderErrorType.CONNECTION


def record_provider_error(config: ModelConfig, error: ModelAPIError) -> None:
    labels = _labels(config)
    PROVIDER_REQUESTS.labels(**labels).inc()
    PROVIDER_ERRORS.labels(**labels, error_type=provider_error_type(error)).inc()


def record_completion(config: ModelConfig, outcome: CompletionOutcome) -> None:
    COMPLETIONS.labels(**_labels(config), outcome=outcome).inc()


def completion_outcome(error: BaseException, *, structured: bool) -> CompletionOutcome:
    """The outcome of a completion that raised ``error`` (pydantic-ai's, not yet mapped)."""
    if isinstance(error, ModelAPIError):
        if provider_error_type(error) == ProviderErrorType.TIMEOUT:
            return CompletionOutcome.PROVIDER_TIMEOUT
        return CompletionOutcome.PROVIDER_ERROR
    if isinstance(error, UnexpectedModelBehavior):
        return (
            CompletionOutcome.SCHEMA_FAILURE
            if structured
            else CompletionOutcome.PROVIDER_ERROR
        )
    return CompletionOutcome.ERROR


_LIMIT_REJECTIONS = Counter(
    "modela_usage_limit_rejections",
    "Calls refused before reaching the provider because a usage limit is used up",
    [*LABELS, "limit_type", "scope"],
)


def record_usage_limit_rejection(
    config: ModelConfig, *, limit_type: str, scope: str
) -> None:
    _LIMIT_REJECTIONS.labels(
        config.slug, config.provider, config.model, limit_type, scope
    ).inc()
