"""Prometheus metrics for model calls (tesserahq/modela#157)."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import httpx2
import pytest
from prometheus_client import REGISTRY, generate_latest
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
)

from app.exceptions.provider_errors import ProviderError, ProviderTimeoutError
from app.exceptions.structured_output_validation_error import (
    StructuredOutputValidationError,
)
from app.inference.agent_runner import AgentRunner
from app.inference.model import ModelaModel
from app.infra.metrics import ProviderErrorType, provider_error_type


def _config(slug: str):
    config = MagicMock()
    config.slug = slug
    config.provider = "openai"
    config.model = "gpt-4o"
    config.temperature = None
    config.max_tokens = None
    config.top_p = None
    return config


def _model(inner, slug: str) -> ModelaModel:
    return ModelaModel(inner, _config(slug), project_id="p", request_id="r")


def _labels(slug: str, **extra) -> dict[str, str]:
    return {"slug": slug, "provider": "openai", "model": "gpt-4o", **extra}


def _value(name: str, slug: str, **extra) -> float:
    return REGISTRY.get_sample_value(name, _labels(slug, **extra)) or 0.0


@pytest.fixture
def slug() -> str:
    return f"test-{uuid4().hex[:8]}"


@pytest.fixture(autouse=True)
def no_usage_task():
    with patch("app.inference.model.log_completion_usage"):
        yield


def _response(input_tokens=1000, output_tokens=500):
    response = MagicMock()
    response.usage.input_tokens = input_tokens
    response.usage.output_tokens = output_tokens
    return response


@pytest.mark.asyncio
async def test_a_provider_request_counts_tokens_cost_and_latency(slug):
    inner = MagicMock()
    inner.request = AsyncMock(return_value=_response())

    await _model(inner, slug).request([], None, MagicMock())

    assert _value("modela_provider_requests_total", slug) == 1
    assert _value("modela_tokens_total", slug, direction="input") == 1000
    assert _value("modela_tokens_total", slug, direction="output") == 500
    assert _value("modela_cost_usd_total", slug) > 0
    assert _value("modela_provider_request_duration_seconds_count", slug) == 1


@pytest.mark.asyncio
async def test_a_streamed_request_counts_its_usage(slug):
    inner = MagicMock()
    stream = SimpleNamespace(
        usage=SimpleNamespace(input_tokens=7, output_tokens=3),
        finish_reason="stop",
        _request_start_ns=None,
    )

    @asynccontextmanager
    async def request_stream(*args, **kwargs):
        yield stream

    inner.request_stream = request_stream

    async with _model(inner, slug).request_stream([], None, MagicMock()):
        pass

    assert _value("modela_tokens_total", slug, direction="input") == 7
    assert _value("modela_tokens_total", slug, direction="output") == 3
    assert _value("modela_provider_request_duration_seconds_count", slug) == 1


@pytest.mark.asyncio
async def test_a_failed_provider_request_counts_its_error_type(slug):
    inner = MagicMock()
    inner.request = AsyncMock(side_effect=ModelHTTPError(429, "gpt-4o"))

    with pytest.raises(ModelHTTPError):
        await _model(inner, slug).request([], None, MagicMock())

    assert _value("modela_provider_requests_total", slug) == 1
    assert _value("modela_provider_errors_total", slug, error_type="rate_limited") == 1
    assert _value("modela_tokens_total", slug, direction="input") == 0


def _timeout() -> ModelAPIError:
    error = ModelAPIError("gpt-4o", "Request timed out.")
    error.__cause__ = httpx2.ReadTimeout("timed out")
    return error


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ModelHTTPError(408, "gpt-4o"), ProviderErrorType.TIMEOUT),
        (ModelHTTPError(504, "gpt-4o"), ProviderErrorType.TIMEOUT),
        (ModelHTTPError(429, "gpt-4o"), ProviderErrorType.RATE_LIMITED),
        (ModelHTTPError(503, "gpt-4o"), ProviderErrorType.SERVER_ERROR),
        (ModelHTTPError(400, "gpt-4o"), ProviderErrorType.CLIENT_ERROR),
        (_timeout(), ProviderErrorType.TIMEOUT),
        (ModelAPIError("gpt-4o", "Connection error."), ProviderErrorType.CONNECTION),
    ],
)
def test_provider_errors_are_typed(error, expected):
    assert provider_error_type(error) == expected


def _runner(slug: str) -> AgentRunner:
    return AgentRunner(_model(MagicMock(), slug))


def _agent(**run_kwargs):
    agent = MagicMock()
    agent.run = AsyncMock(**run_kwargs)
    return agent


@pytest.mark.asyncio
async def test_a_successful_completion_counts_once(slug):
    result = MagicMock()
    result.output = "hi"
    result.usage = SimpleNamespace(input_tokens=1, output_tokens=1)
    with patch(
        "app.inference.agent_runner.Agent",
        return_value=_agent(return_value=result),
    ):
        await _runner(slug).run("hello")

    assert _value("modela_completions_total", slug, outcome="success") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "structured", "raised", "outcome"),
    [
        (
            UnexpectedModelBehavior("bad output"),
            True,
            StructuredOutputValidationError,
            "schema_failure",
        ),
        (UnexpectedModelBehavior("bad"), False, ProviderError, "provider_error"),
        (
            ModelHTTPError(504, "gpt-4o"),
            False,
            ProviderTimeoutError,
            "provider_timeout",
        ),
        (ModelHTTPError(500, "gpt-4o"), False, ProviderError, "provider_error"),
        (RuntimeError("tool failed"), False, RuntimeError, "error"),
    ],
)
async def test_a_failed_completion_counts_its_outcome(
    slug, error, structured, raised, outcome
):
    output_type = MagicMock() if structured else None
    with (
        patch(
            "app.inference.agent_runner.Agent", return_value=_agent(side_effect=error)
        ),
        pytest.raises(raised),
    ):
        await _runner(slug).run("hello", output_type=output_type)

    assert _value("modela_completions_total", slug, outcome=outcome) == 1
    assert _value("modela_completions_total", slug, outcome="success") == 0


def test_the_metrics_are_exposed():
    text = generate_latest(REGISTRY).decode()
    for name in (
        "modela_completions_total",
        "modela_provider_requests_total",
        "modela_provider_errors_total",
        "modela_tokens_total",
        "modela_cost_usd_total",
        "modela_provider_request_duration_seconds",
    ):
        assert f"# TYPE {name.removesuffix('_total')}" in text
