from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.completion_request import CompletionRequest
from app.repositories.model_config_repository import ModelConfigRepository


@pytest.fixture
def config(db: Session):
    return ModelConfigRepository(db).create(
        {
            "slug": "limits-router",
            "name": "Limits router",
            "provider": "openai",
            "model": "gpt-4o",
            "is_default": True,
        }
    )


@pytest.fixture(autouse=True)
def mock_celery_task():
    with patch("app.inference.model.log_completion_usage") as m:
        m.delay = MagicMock()
        yield m


@pytest.fixture(autouse=True)
def mock_openai_api_key():
    settings = MagicMock()
    settings.openai_api_key = "sk-test-fake-key"
    with patch("app.inference.adapters.openai.get_settings", return_value=settings):
        yield


@pytest.fixture
def agent_run():
    result = MagicMock()
    result.output = "ok"
    with patch(
        "app.inference.agent_runner.Agent.run",
        new_callable=AsyncMock,
        return_value=result,
    ) as run:
        yield run


def _complete(client: TestClient, slug: str, project_id: str = "p1"):
    return client.post(
        f"/chat/completions?project_id={project_id}",
        json={"model": slug, "messages": [{"role": "user", "content": "Hi"}]},
    )


def test_set_and_replace_global_limits(client: TestClient):
    created = client.put(
        "/usage-limits/global",
        json={"daily_token_limit": 1000, "monthly_budget_usd": "25.50"},
    )
    replaced = client.put("/usage-limits/global", json={"rpm_limit": 60})

    assert created.status_code == 200
    assert created.json()["scope"] == "global"
    assert created.json()["monthly_budget_usd"] == "25.50"
    assert replaced.status_code == 200
    assert replaced.json()["id"] == created.json()["id"]
    assert replaced.json()["rpm_limit"] == 60
    assert replaced.json()["daily_token_limit"] is None
    assert replaced.json()["monthly_budget_usd"] is None


def test_list_shows_every_scope(client: TestClient, config):
    client.put("/usage-limits/global", json={"rpm_limit": 60})
    client.put("/usage-limits/projects/p1", json={"daily_token_limit": 10})
    client.put(f"/usage-limits/model-configs/{config.id}", json={"rpm_limit": 5})

    items = client.get("/usage-limits").json()["items"]

    assert {(i["scope"], i["project_id"], i["model_config_id"]) for i in items} == {
        ("global", None, None),
        ("project", "p1", None),
        ("model_config", None, str(config.id)),
    }


def test_delete_a_project_override(client: TestClient):
    client.put("/usage-limits/projects/p1", json={"daily_token_limit": 10})

    deleted = client.delete("/usage-limits/projects/p1")
    again = client.delete("/usage-limits/projects/p1")
    recreated = client.put("/usage-limits/projects/p1", json={"rpm_limit": 1})

    assert deleted.status_code == 204
    assert again.status_code == 404
    assert recreated.status_code == 200
    assert client.get("/usage-limits").json()["total"] == 1


def test_delete_global_without_a_row_is_404(client: TestClient):
    assert client.delete("/usage-limits/global").status_code == 404


def test_model_config_limit_needs_an_existing_config(client: TestClient):
    response = client.put(f"/usage-limits/model-configs/{uuid4()}", json={})

    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [{"rpm_limit": 0}, {"daily_token_limit": -1}, {"monthly_budget_usd": "-1"}],
)
def test_rejects_invalid_limits(client: TestClient, payload):
    assert client.put("/usage-limits/global", json=payload).status_code == 422


def test_completion_over_budget_returns_402_before_the_provider(
    client: TestClient, db: Session, config, agent_run
):
    client.put(
        f"/usage-limits/model-configs/{config.id}", json={"monthly_budget_usd": "1"}
    )
    db.add(
        CompletionRequest(
            request_id="r",
            project_id="other",
            model_config_slug=config.slug,
            provider="openai",
            model="gpt-4o",
            input_tokens=10,
            output_tokens=10,
            cost_estimate_usd=Decimal("1.20"),
            created_at=datetime.now(UTC).replace(tzinfo=None),
        )
    )
    db.flush()

    response = _complete(client, config.slug)

    assert response.status_code == 402
    body = response.json()
    assert body["code"] == "usage_limit_exceeded"
    assert body["limit_type"] == "monthly_budget_usd"
    assert body["scope"] == "model_config"
    assert body["limit"] == "1.00"
    assert body["used"] == "1.20000000"
    assert body["detail"] == "Monthly budget exhausted for this model config."
    agent_run.assert_not_called()


def test_completion_over_rate_limit_returns_429_with_retry_after(
    client: TestClient, config, agent_run
):
    client.put("/usage-limits/global", json={"rpm_limit": 1})
    counter = MagicMock()
    counter.hit.return_value = 2

    with patch("app.services.usage_limits._default_counter", counter):
        response = _complete(client, config.slug)

    assert response.status_code == 429
    assert response.json()["limit_type"] == "rpm"
    assert 1 <= int(response.headers["Retry-After"]) <= 60
    agent_run.assert_not_called()


def test_completion_within_limits_runs(client: TestClient, config, agent_run):
    client.put("/usage-limits/global", json={"daily_token_limit": 1000})

    response = _complete(client, config.slug)

    assert response.status_code == 200
    agent_run.assert_called_once()
