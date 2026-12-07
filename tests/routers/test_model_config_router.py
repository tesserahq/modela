import pytest
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.repositories.model_config_repository import ModelConfigRepository
from app.models.system_prompt import SystemPrompt, SystemPromptVersion


@pytest.fixture
def config_payload():
    return {
        "slug": "router-test-model",
        "name": "Router Test Model",
        "provider": "openai",
        "model": "gpt-4o",
        "is_default": False,
    }


@pytest.fixture
def existing_config(db: Session):
    return ModelConfigRepository(db).create(
        {
            "slug": "existing-router",
            "name": "Existing",
            "provider": "openai",
            "model": "gpt-4o",
        }
    )


def test_create_model_config(client: TestClient, config_payload):
    response = client.post("/model-configs", json=config_payload)

    assert response.status_code == 201
    data = response.json()
    assert data["slug"] == config_payload["slug"]
    assert data["provider"] == "openai"
    assert "id" in data


def test_list_model_configs(client: TestClient, existing_config):
    response = client.get("/model-configs")

    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert any(item["slug"] == "existing-router" for item in data["items"])


def test_get_model_config(client: TestClient, existing_config):
    response = client.get(f"/model-configs/{existing_config.id}")

    assert response.status_code == 200
    assert response.json()["id"] == str(existing_config.id)
    assert response.json()["slug"] == existing_config.slug


def test_get_model_config_not_found(client: TestClient):
    response = client.get(f"/model-configs/{uuid4()}")

    assert response.status_code == 404


def test_update_model_config(client: TestClient, existing_config):
    response = client.put(
        f"/model-configs/{existing_config.id}",
        json={"name": "Renamed", "max_tokens": 512},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Renamed"
    assert data["max_tokens"] == 512


def test_update_model_config_provider_and_model(client: TestClient, existing_config):
    response = client.put(
        f"/model-configs/{existing_config.id}",
        json={"provider": "anthropic", "model": "claude-sonnet-4-20250514"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "anthropic"
    assert data["model"] == "claude-sonnet-4-20250514"
    assert data["name"] == existing_config.name


def test_update_model_config_not_found(client: TestClient):
    response = client.put(f"/model-configs/{uuid4()}", json={"name": "X"})

    assert response.status_code == 404


def test_delete_model_config(client: TestClient, existing_config):
    response = client.delete(f"/model-configs/{existing_config.id}")

    assert response.status_code == 204


def test_delete_model_config_not_found(client: TestClient):
    response = client.delete(f"/model-configs/{uuid4()}")

    assert response.status_code == 404


def test_create_sets_default_clears_previous(
    client: TestClient, existing_config, db: Session
):
    client.put(f"/model-configs/{existing_config.id}", json={"is_default": True})

    response = client.post(
        "/model-configs",
        json={
            "slug": "new-default",
            "name": "New Default",
            "provider": "openai",
            "model": "gpt-4o",
            "is_default": True,
        },
    )

    assert response.status_code == 201
    previous = ModelConfigRepository(db).get_by_slug(existing_config.slug)
    assert previous.is_default is False


def test_create_anthropic_config_rejects_temperature_and_top_p_together(
    client: TestClient,
):
    response = client.post(
        "/model-configs",
        json={
            "slug": "anthropic-both",
            "name": "Anthropic Both",
            "provider": "anthropic",
            "model": "claude-sonnet-4-20250514",
            "temperature": 0.7,
            "top_p": 0.9,
        },
    )

    assert response.status_code == 422
    assert "temperature and top_p cannot both be set" in response.json()["detail"]


def test_create_anthropic_config_rejects_temperature_above_provider_max(
    client: TestClient,
):
    response = client.post(
        "/model-configs",
        json={
            "slug": "anthropic-hot",
            "name": "Anthropic Hot",
            "provider": "anthropic",
            "model": "claude-sonnet-4-20250514",
            "temperature": 1.5,
        },
    )

    assert response.status_code == 422
    assert "temperature must be <= 1.0" in response.json()["detail"]


def test_create_model_config_invalid_payload_returns_422(client: TestClient):
    response = client.post(
        "/model-configs",
        json={"slug": "x", "name": "Missing provider and model fields"},
    )

    assert response.status_code == 422


def test_list_model_configs_response_is_paginated(client: TestClient, existing_config):
    response = client.get("/model-configs")

    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 1


def test_response_includes_null_system_prompt_when_not_set(
    client: TestClient, existing_config
):
    response = client.get(f"/model-configs/{existing_config.id}")

    assert response.status_code == 200
    assert response.json()["system_prompt"] is None


def test_response_embeds_system_prompt_when_set(
    client: TestClient, db: Session, existing_config
):
    prompt = SystemPrompt(name="test-embed-prompt")
    db.add(prompt)
    db.flush()

    version = SystemPromptVersion(
        system_prompt_id=prompt.id,
        content="You are a test assistant.",
        version_number=1,
    )
    db.add(version)
    db.flush()

    prompt.current_version_id = version.id
    existing_config.system_prompt_id = prompt.id
    db.commit()

    response = client.get(f"/model-configs/{existing_config.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["system_prompt_id"] == str(prompt.id)
    sp = data["system_prompt"]
    assert sp is not None
    assert sp["id"] == str(prompt.id)
    assert sp["name"] == "test-embed-prompt"
    assert sp["content"] == "You are a test assistant."


def test_list_embeds_system_prompt(client: TestClient, db: Session, existing_config):
    prompt = SystemPrompt(name="list-embed-prompt")
    db.add(prompt)
    db.flush()

    version = SystemPromptVersion(
        system_prompt_id=prompt.id,
        content="List test prompt.",
        version_number=1,
    )
    db.add(version)
    db.flush()

    prompt.current_version_id = version.id
    existing_config.system_prompt_id = prompt.id
    db.commit()

    response = client.get("/model-configs")

    assert response.status_code == 200
    items = response.json()["items"]
    match = next((i for i in items if i["slug"] == existing_config.slug), None)
    assert match is not None
    assert match["system_prompt"]["content"] == "List test prompt."


def test_list_model_config_types(client: TestClient):
    response = client.get("/model-configs/types")

    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    items = data["items"]
    ids = [item["id"] for item in items]
    assert set(ids) == {"chat", "summary", "generation", "scan", "embedding"}
    for item in items:
        assert "name" in item
        assert "description" in item
        assert item["name"]
        assert item["description"]


def test_update_model_config_null_on_required_field_returns_422(
    client: TestClient, db: Session, existing_config
):
    # A rejected request rolls back the shared test session; commit the fixture
    # (the test transaction still rolls it back) so the read-back can see it.
    db.commit()
    response = client.put(
        f"/model-configs/{existing_config.id}", json={"name": None, "max_tokens": 64}
    )

    assert response.status_code == 422
    assert "name cannot be null" in response.text
    unchanged = client.get(f"/model-configs/{existing_config.id}").json()
    assert unchanged["name"] == "Existing"
    assert unchanged["max_tokens"] is None


def test_update_model_config_null_clears_nullable_field(
    client: TestClient, existing_config
):
    client.put(f"/model-configs/{existing_config.id}", json={"max_tokens": 64})
    response = client.put(
        f"/model-configs/{existing_config.id}", json={"max_tokens": None}
    )

    assert response.status_code == 200
    assert response.json()["max_tokens"] is None
