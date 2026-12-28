"""`log_content`: prompts and responses are stored only for ModelConfigs that opt in (#161)."""

from uuid import uuid4

import pytest

from app.models.completion_request import CompletionRequest


@pytest.fixture
def payload():
    return {
        "slug": f"log-content-{uuid4().hex[:8]}",
        "name": "Log content",
        "provider": "openai",
        "model": "gpt-4o",
    }


def test_it_is_off_unless_asked_for(client, payload):
    created = client.post("/model-configs", json=payload)

    assert created.status_code == 201
    assert created.json()["log_content"] is False


def test_it_can_be_turned_on_and_off(client, payload):
    created = client.post("/model-configs", json={**payload, "log_content": True})
    assert created.json()["log_content"] is True

    url = f"/model-configs/{created.json()['id']}"
    renamed = client.put(url, json={"name": "Renamed"})
    assert renamed.status_code == 200
    assert renamed.json()["log_content"] is True

    client.put(url, json={"log_content": False})
    assert client.get(url).json()["log_content"] is False


def test_the_usage_log_has_no_place_for_content():
    """Fails when a column is added to the usage log.

    If the column holds prompts or responses (PRD 0017), store it only when
    the ModelConfig's `log_content` is on, and test that it stays empty when
    it is off. Then add it here.
    """
    assert {column.name for column in CompletionRequest.__table__.columns} == {
        "id",
        "request_id",
        "project_id",
        "model_config_slug",
        "provider",
        "model",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "cost_estimate_usd",
        "finish_reason",
        "job",
        "prompt_version",
        "account_hash",
        "created_by_id",
        "created_at",
        "updated_at",
    }
