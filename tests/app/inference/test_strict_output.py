"""Strict mode on the wire, and what is logged about rejected answers (#178)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider

from app.commands.completions.schema_to_model import schema_to_model
from app.exceptions.structured_output_validation_error import (
    StructuredOutputValidationError,
)
from app.inference.agent_runner import AgentRunner
from app.inference.model import ModelaModel

SCHEMA = {
    "type": "object",
    "properties": {
        "ideas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "year": {"type": "integer"},
                    "note": {"type": "string"},
                },
                "required": ["title", "year"],
            },
        }
    },
    "required": ["ideas"],
}
VALID = {"ideas": [{"title": "Private title", "year": 2028}]}


@pytest.fixture(autouse=True)
def usage_log():
    with patch("app.inference.model.log_completion_usage") as task:
        yield task


def _model(inner, provider="anthropic", *, strict=False):
    config = SimpleNamespace(
        slug="ideas",
        provider=provider,
        model=inner.model_name,
        temperature=None,
        max_tokens=None,
        top_p=None,
        strict_output=strict,
    )
    return ModelaModel(inner, config, "project", "request")


class _Sent(Exception):
    pass


async def _tool_sent(provider, *, strict):
    """The output tool as the provider's SDK receives it."""
    sent = {}

    async def create(**kwargs):
        sent.update(kwargs)
        raise _Sent

    if provider == "anthropic":
        inner = AnthropicModel(
            "claude-sonnet-5", provider=AnthropicProvider(api_key="offline")
        )
        inner.client.beta.messages.create = create
    else:
        inner = OpenAIChatModel(
            "gpt-4o-mini", provider=OpenAIProvider(api_key="offline")
        )
        inner.client.chat.completions.create = create

    with pytest.raises(_Sent):
        await AgentRunner(_model(inner, provider, strict=strict)).run(
            "hi", output_type=schema_to_model(SCHEMA)
        )
    tool = sent["tools"][0]
    return tool.get("function", tool)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["anthropic", "openai"])
async def test_strict_mode_is_sent_only_when_the_config_asks(provider):
    assert not (await _tool_sent(provider, strict=False)).get("strict")

    tool = await _tool_sent(provider, strict=True)
    assert tool["strict"] is True
    schema = tool.get("input_schema") or tool["parameters"]
    assert schema["additionalProperties"] is False


async def _run(answers, **kwargs):
    remaining = iter(answers)

    def answer(messages, info):
        args = next(remaining)
        if isinstance(args, str):
            return ModelResponse(parts=[TextPart(args)])
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return await AgentRunner(_model(FunctionModel(answer))).run(
        "hi", output_type=schema_to_model(SCHEMA), **kwargs
    )


@pytest.fixture
def rejections():
    """The rejections logged, as text.

    Not `caplog`: running migrations in the same session disables loggers.
    """
    lines: list[str] = []
    with patch("app.inference.output_rejection.logger") as logger:
        logger.warning.side_effect = lambda message, *args: lines.append(message % args)
        yield lines


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad, reason",
    [
        ({"ideas": json.dumps(VALID["ideas"])}, "list_type at ideas"),
        ({"ideas": [{"title": "Private title"}] * 3}, "missing at ideas.*.year (x3)"),
        ("Private title, in prose", "json_invalid at (root)"),
    ],
)
async def test_a_rejected_answer_logs_why_but_not_what(rejections, bad, reason):
    result = await _run([bad, VALID])

    assert result.output["ideas"][0]["year"] == 2028
    assert rejections == [
        f"Structured answer rejected for ModelConfig ideas, asking again: {reason}"
    ]
    assert "Private" not in "".join(rejections)


@pytest.mark.asyncio
async def test_the_last_rejected_answer_is_logged_too(rejections):
    bad = {"ideas": "Private title"}
    with pytest.raises(StructuredOutputValidationError):
        await _run([bad, bad], max_result_retries=1)

    assert [line.split(", ")[1] for line in rejections] == [
        "asking again: list_type at ideas",
        "no retries left: list_type at ideas",
    ]
    assert "Private" not in "".join(rejections)


@pytest.mark.asyncio
async def test_a_valid_answer_logs_nothing(rejections):
    await _run([VALID])

    assert rejections == []


@pytest.mark.asyncio
async def test_the_retry_limit_reaches_the_library_when_streaming():
    """The run tests above cover `run`; a renamed argument fails here too."""

    async def stream(messages, info):
        yield "Hello"

    runner = AgentRunner(_model(FunctionModel(stream_function=stream)))
    chunks = [chunk async for chunk in runner.run_stream("hi", max_result_retries=2)]

    assert "".join(chunk for chunk in chunks if isinstance(chunk, str)) == "Hello"
