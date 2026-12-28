"""The attribution a caller sends reaches the usage log, on every endpoint."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.repositories.model_config_repository import ModelConfigRepository
from app.repositories.system_prompt_repository import SystemPromptRepository

SENT = {
    "job": "family-ideas",
    "prompt_version": "p4.v1",
    "account_hash": "0123456789abcdef" * 4,
}
HEADERS = {
    "X-Modela-Job": SENT["job"],
    "X-Modela-Prompt-Version": SENT["prompt_version"],
    "X-Modela-Account-Hash": SENT["account_hash"],
}
SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
}


def _answer(messages, info):
    if info.output_tools:
        part = ToolCallPart(info.output_tools[0].name, {"name": "Ana"})
    else:
        part = TextPart("Hi")
    return ModelResponse(parts=[part], finish_reason="length")


async def _stream(messages, info):
    yield "Hi"


@pytest.fixture(autouse=True)
def usage_log():
    adapter = MagicMock()
    adapter.create_model.return_value = FunctionModel(_answer, stream_function=_stream)
    with (
        patch("app.inference.factory.get_adapter", return_value=adapter),
        patch("app.inference.model.log_completion_usage") as task,
    ):
        yield task.delay


@pytest.fixture
def make_config(db):
    def make(config_type="chat", **fields):
        return ModelConfigRepository(db).create(
            {
                "slug": f"attribution-{uuid4().hex[:8]}",
                "name": "Attribution",
                "provider": "openai",
                "model": "gpt-4o",
                "config_type": config_type,
                **fields,
            }
        )

    return make


def _complete(client, config, headers=None, **body):
    return client.post(
        "/chat/completions",
        json={
            "model": config.slug,
            "messages": [{"role": "user", "content": "Hello"}],
            **body,
        },
        headers=headers or {},
    )


def _logged(usage_log):
    usage_log.assert_called_once()
    return usage_log.call_args.kwargs


def test_completion(client, make_config, usage_log):
    assert _complete(client, make_config(), HEADERS).status_code == 200

    logged = _logged(usage_log)
    assert SENT.items() <= logged.items()
    assert logged["finish_reason"] == "length"


def test_streamed_completion(client, make_config, usage_log):
    response = _complete(client, make_config(), HEADERS, stream=True)

    assert response.status_code == 200
    assert "[DONE]" in response.text
    assert SENT.items() <= _logged(usage_log).items()


def test_scan(client, make_config, usage_log):
    config = make_config("scan", output_schema=SCHEMA)
    with patch("app.commands.scan.create_scan_command.validate_file_url"):
        response = client.post(
            "/scan/file",
            json={
                "file_url": "https://example.com/id.png",
                "mime_type": "image/png",
                "model": config.slug,
            },
            headers=HEADERS,
        )

    assert response.status_code == 200
    assert SENT.items() <= _logged(usage_log).items()


@pytest.mark.parametrize(
    "path,body",
    [
        ("/summarize/text", {"content": "A long text"}),
        (
            "/summarize/file",
            {"file_url": "https://example.com/a.pdf", "mime_type": "application/pdf"},
        ),
    ],
)
def test_summarize(client, make_config, usage_log, path, body):
    config = make_config("summary")
    with patch("app.commands.summarize.create_summarize_command.validate_file_url"):
        response = client.post(
            path, json={**body, "model": config.slug}, headers=HEADERS
        )

    assert response.status_code == 200
    assert SENT.items() <= _logged(usage_log).items()


def test_without_headers_nothing_extra_is_sent(client, make_config, usage_log):
    """A worker on the previous release refuses arguments it doesn't know."""
    assert _complete(client, make_config()).status_code == 200

    assert not SENT.keys() & _logged(usage_log).keys()


def test_the_configs_prompt_version_is_the_fallback(client, db, make_config, usage_log):
    prompt = SystemPromptRepository(db).create_prompt(
        name="attribution-prompt", initial_content="Be brief."
    )
    config = make_config(system_prompt_id=prompt.id)

    assert _complete(client, config).status_code == 200
    assert _logged(usage_log)["prompt_version"] == "attribution-prompt@1"

    usage_log.reset_mock()
    assert _complete(client, config, HEADERS).status_code == 200
    assert _logged(usage_log)["prompt_version"] == "p4.v1"


@pytest.mark.parametrize(
    "header,value",
    [
        # An account id, with and without hyphens, is not a hash.
        ("X-Modela-Account-Hash", "7d2c1f0e-6a55-4f0b-9b3a-0d3f4f1c2b1a"),
        ("X-Modela-Account-Hash", "7d2c1f0e6a554f0b9b3a0d3f4f1c2b1a"),
        ("X-Modela-Job", "Family Ideas"),
        ("X-Modela-Prompt-Version", "v" * 101),
    ],
)
def test_a_malformed_header_is_refused(client, make_config, usage_log, header, value):
    assert _complete(client, make_config(), {header: value}).status_code == 422
    usage_log.assert_not_called()
