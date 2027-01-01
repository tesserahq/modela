"""What each catalog model's provider receives, through the real SDKs."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
import pytest
from pydantic import BaseModel
from pydantic_ai import FunctionToolset

from app.exceptions.provider_errors import ProviderError
from app.inference.adapters.registry import get_adapter
from app.inference.agent_runner import AgentRunner
from app.inference.model import ModelaModel


class Answer(BaseModel):
    text: str


@pytest.fixture
def send(monkeypatch):
    """Run one request and return the (path, headers, body) that was sent."""
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "offline")

    async def run(provider, model, *, temperature=None, top_p=None, structured=False):
        sent = []

        async def handle(transport, request):
            sent.append(request)
            return httpx2.Response(400, json={"error": {"message": "offline"}})

        config = SimpleNamespace(
            slug="test",
            provider=provider,
            model=model,
            temperature=temperature,
            max_tokens=500,
            top_p=top_p,
            strict_output=False,
        )
        toolset = FunctionToolset()
        toolset.add_function(lambda: "pong", name="ping", description="Ping.")
        runner = AgentRunner(
            ModelaModel(get_adapter(provider).create_model(model), config, "p", "r")
        )
        with (
            patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", handle),
            pytest.raises(ProviderError),
        ):
            await runner.run(
                "hi",
                output_type=Answer if structured else None,
                toolsets=None if structured else [toolset],
            )
        request = sent[-1]
        return request.url.path, request.headers, json.loads(request.content)

    return run


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("model", ["gpt-6-luna", "gpt-6.1-terra"])
async def test_reasoning_is_off_so_chat_completions_accepts_tools(
    send, model, structured
):
    path, _, body = await send("openai", model, temperature=1.0, structured=structured)

    assert path == "/v1/chat/completions"
    assert body["reasoning_effort"] == "none"
    assert body["tools"]
    assert body["temperature"] == 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("model", ["gpt-6.2-sol", "gpt-6.3-astra"])
async def test_models_that_always_reason_use_the_responses_api(send, model, structured):
    path, _, body = await send("openai", model, temperature=1.0, structured=structured)

    assert path == "/v1/responses"
    assert body["store"] is False
    assert body["tools"]
    assert "temperature" not in body


@pytest.mark.asyncio
async def test_models_without_reasoning_are_sent_as_before(send):
    path, _, body = await send("openai", "gpt-4o-mini", temperature=1.0, top_p=1.0)

    assert path == "/v1/chat/completions"
    assert "reasoning_effort" not in body
    assert (body["temperature"], body["top_p"]) == (1.0, 1.0)


@pytest.mark.asyncio
async def test_haiku_4_5_keeps_its_temperature(send):
    _, headers, body = await send(
        "anthropic", "claude-haiku-4-5-20251001", temperature=0.3
    )

    # Later API versions refuse temperature on every model.
    assert headers["anthropic-version"] == "2023-06-01"
    assert body["temperature"] == 0.3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model",
    ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6", "claude-fable-5-2"],
)
async def test_models_that_refuse_temperature_are_not_sent_it(send, model):
    _, _, body = await send("anthropic", model, temperature=0.3)

    assert "temperature" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model", ["claude-haiku-4-5-20251001", "claude-sonnet-5", "claude-haiku-5-5"]
)
async def test_structured_answers_are_forced_where_the_model_allows_it(send, model):
    _, _, body = await send("anthropic", model, structured=True)

    assert body["tool_choice"]["type"] in {"any", "tool"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model", ["claude-sonnet-5-6", "claude-opus-5-6", "claude-fable-5-2"]
)
async def test_structured_answers_are_not_forced_where_the_model_refuses(send, model):
    _, _, body = await send("anthropic", model, structured=True)

    assert body.get("tool_choice", {}).get("type") not in {"any", "tool"}
    assert body["output_config"]["format"]["type"] == "json_schema"
