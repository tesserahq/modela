import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from uuid import UUID

from opentelemetry import trace
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse
from pydantic_ai.settings import ModelSettings

from app.inference.adapters.parameter_validation import (
    clamp_model_config_parameter,
    resolve_provider_settings,
)
from app.inference.attribution import CallAttribution
from app.inference.output_rejection import (
    RejectedOutput,
    log_rejected_output,
    output_retries,
)
from app.infra.metrics import record_provider_error, record_provider_request
from app.infra.telemetry import safe_instrument_span
from app.models.model_config import ModelConfig
from app.tasks.log_completion_usage import log_completion_usage

tracer = trace.get_tracer(__name__)


class ModelaModel(Model):
    """pydantic-ai Model wrapper that applies ModelConfig params and logs usage."""

    _provider = None  # type: ignore[assignment]

    def __init__(
        self,
        inner: Model,
        model_config: ModelConfig,
        project_id: str,
        request_id: str,
        *,
        user_id: UUID | None = None,
        attribution: CallAttribution | None = None,
    ) -> None:
        super().__init__()
        self._inner = inner
        self._model_config = model_config
        self._project_id = project_id
        self._request_id = request_id
        self._user_id = user_id
        self._attribution = attribution or CallAttribution()
        self._request_attempt = 0
        self._rejected_outputs: list[RejectedOutput] = []

    @property
    def modela_config(self) -> ModelConfig:
        """The ModelConfig this model applies."""
        return self._model_config

    def _can_force_output_tool(self) -> bool:
        """Whether turning thinking off lets a structured answer be forced.

        These models don't think when a tool call is forced, so pydantic-ai
        stops forcing it while thinking is on. Structured answers keep the
        forced call, and the cost and latency that come with it.
        """
        profile = self._inner.profile
        return profile.get("supports_forced_tool_choice", True) and profile.get(
            "forced_tool_choice_disables_thinking", False
        )

    def _next_request_attempt(self) -> int:
        self._request_attempt += 1
        return self._request_attempt

    def _span_attributes(self, attempt: int, *, streamed: bool) -> dict[str, object]:
        return {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": self._model_config.provider,
            "gen_ai.request.model": self._model_config.model,
            "modela.model_config.slug": self._model_config.slug,
            "modela.request.attempt": attempt,
            "modela.request.streamed": streamed,
        }

    async def _enqueue_usage(
        self,
        *,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        finish_reason: str | None,
    ) -> None:
        usage_kwargs = {
            "request_id": self._request_id,
            "project_id": self._project_id,
            "model_config_slug": self._model_config.slug,
            "provider": self._model_config.provider,
            "model": self._model_config.model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "finish_reason": finish_reason,
            "latency_ms": latency_ms,
            "created_by_id": str(self._user_id) if self._user_id else None,
        }
        # Only what is set: a worker still on the previous release refuses
        # arguments it doesn't know, and the usage row would be lost.
        usage_kwargs |= {
            name: value
            for name, value in asdict(self._attribution).items()
            if value is not None
        }
        await asyncio.to_thread(log_completion_usage.delay, **usage_kwargs)

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    @property
    def system(self) -> str:
        return self._inner.system

    async def __aenter__(self):
        await self._inner.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self._inner.__aexit__(exc_type, exc_val, exc_tb)

    def prepare_messages(
        self,
        messages: list[ModelMessage],
        model_request_parameters: ModelRequestParameters | None = None,
    ) -> list[ModelMessage]:
        # The provider's own model rewrites retries into plain prompts, so a
        # rejected answer can only be recognized before that.
        if model_request_parameters is not None:
            self._rejected_outputs = output_retries(messages, model_request_parameters)
        return self._inner.prepare_messages(messages, model_request_parameters)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        for retry in self._rejected_outputs:
            log_rejected_output(self._model_config.slug, retry)
        self._rejected_outputs = []
        effective_settings = _apply_config_params(self._model_config, model_settings)
        if model_request_parameters.output_tools and self._can_force_output_tool():
            effective_settings.setdefault("thinking", False)
        attempt = self._next_request_attempt()
        with safe_instrument_span(
            tracer,
            "inference.model.request",
            attributes=self._span_attributes(attempt, streamed=False),
        ) as span:
            start = time.monotonic()
            try:
                response = await self._inner.request(
                    messages, effective_settings, model_request_parameters
                )
            except ModelAPIError as error:
                record_provider_error(self._model_config, error)
                raise
            seconds = time.monotonic() - start
            latency_ms = int(seconds * 1000)
            span.set_attribute(
                "gen_ai.usage.input_tokens", response.usage.input_tokens or 0
            )
            span.set_attribute(
                "gen_ai.usage.output_tokens", response.usage.output_tokens or 0
            )
            span.set_attribute("modela.provider.latency_ms", latency_ms)

        record_provider_request(
            self._model_config,
            input_tokens=response.usage.input_tokens or 0,
            output_tokens=response.usage.output_tokens or 0,
            seconds=seconds,
        )
        await self._enqueue_usage(
            input_tokens=response.usage.input_tokens or 0,
            output_tokens=response.usage.output_tokens or 0,
            latency_ms=latency_ms,
            finish_reason=response.finish_reason,
        )

        return response

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context=None,
    ) -> AsyncIterator[StreamedResponse]:
        effective_settings = _apply_config_params(self._model_config, model_settings)
        attempt = self._next_request_attempt()
        with safe_instrument_span(
            tracer,
            "inference.model.request",
            attributes=self._span_attributes(attempt, streamed=True),
        ) as span:
            start = time.monotonic()
            try:
                async with self._inner.request_stream(
                    messages,
                    effective_settings,
                    model_request_parameters,
                    run_context,
                ) as stream:
                    yield stream
            except ModelAPIError as error:
                record_provider_error(self._model_config, error)
                raise
            seconds = time.monotonic() - start
            latency_ms = int(seconds * 1000)
            usage = stream.usage
            span.set_attribute("gen_ai.usage.input_tokens", usage.input_tokens or 0)
            span.set_attribute("gen_ai.usage.output_tokens", usage.output_tokens or 0)
            span.set_attribute("modela.provider.latency_ms", latency_ms)
        record_provider_request(
            self._model_config,
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            seconds=seconds,
        )
        await self._enqueue_usage(
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            latency_ms=latency_ms,
            finish_reason=stream.finish_reason,
        )


def _apply_config_params(
    config: ModelConfig, model_settings: ModelSettings | None
) -> ModelSettings:
    settings: dict = dict(model_settings or {})
    if config.temperature is not None:
        settings["temperature"] = clamp_model_config_parameter(
            config.provider, "temperature", config.temperature
        )
    if config.max_tokens is not None:
        settings["max_tokens"] = clamp_model_config_parameter(
            config.provider, "max_tokens", config.max_tokens
        )
    if config.top_p is not None:
        settings["top_p"] = clamp_model_config_parameter(
            config.provider, "top_p", config.top_p
        )
    return resolve_provider_settings(config.provider, settings)  # type: ignore[return-value]
