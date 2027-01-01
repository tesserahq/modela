from unittest.mock import MagicMock, patch

import genai_prices
import pytest


def _assert_contiguous_families(
    model_ids: list[str], families: tuple[str, ...]
) -> None:
    """Fail if any family's ids are split up rather than appearing together."""

    def family_of(model_id: str) -> str:
        for name in families:
            if name in model_id:
                return name
        return model_id

    seen_order: list[str] = []
    for model_id in model_ids:
        fam = family_of(model_id)
        if fam not in seen_order:
            seen_order.append(fam)
        elif seen_order[-1] != fam:
            pytest.fail(
                f"Family '{fam}' is not contiguous in {model_ids} "
                f"(families in order: {[family_of(m) for m in model_ids]})"
            )


def test_list_providers_includes_parameter_specs(client):
    response = client.get("/providers")

    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}

    anthropic = providers["anthropic"]
    assert anthropic["parameters"]["temperature"] == {
        "default": 1.0,
        "min": 0.0,
        "max": 1.0,
    }
    assert anthropic["parameters"]["top_p"] == {
        "default": None,
        "min": 0.0,
        "max": 1.0,
    }
    assert anthropic["parameters"]["exclusive_parameter_groups"] == [
        ["temperature", "top_p"]
    ]

    openai = providers["openai"]
    assert openai["parameters"]["temperature"] == {
        "default": 1.0,
        "min": 0.0,
        "max": 2.0,
    }


def test_list_providers_includes_pricing_for_known_models(client):
    response = client.get("/providers")

    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}

    openai_models = {m["id"]: m for m in providers["openai"]["models"]}
    gpt_4o = openai_models["gpt-4o"]
    assert float(gpt_4o["input_price_per_mtok"]) > 0
    assert float(gpt_4o["output_price_per_mtok"]) > 0


def test_every_listed_model_has_pricing(client):
    """A model without a price is logged at $0 and escapes its budget."""
    unpriced = [
        model["id"]
        for provider in client.get("/providers").json()
        for model in provider["models"]
        if not (model["input_price_per_mtok"] and model["output_price_per_mtok"])
    ]

    assert unpriced == []


def test_list_providers_omits_pricing_for_unrecognized_models(client):
    real_calc_price = genai_prices.calc_price

    def calc_price(usage, model_ref, *, provider_id):
        if model_ref == "claude-opus-5":
            raise LookupError(f"Unable to find model with {model_ref=!r}")
        return real_calc_price(usage, model_ref, provider_id=provider_id)

    with patch("app.services.pricing.genai_prices.calc_price", side_effect=calc_price):
        response = client.get("/providers")

    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}

    anthropic_models = {m["id"]: m for m in providers["anthropic"]["models"]}
    unrecognized_model = anthropic_models["claude-opus-5"]
    assert unrecognized_model["input_price_per_mtok"] is None
    assert unrecognized_model["output_price_per_mtok"] is None


def test_list_providers_groups_models_by_family(client):
    response = client.get("/providers")

    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}

    anthropic_ids = [m["id"] for m in providers["anthropic"]["models"]]
    _assert_contiguous_families(anthropic_ids, ("opus", "sonnet", "haiku", "fable"))

    openai_ids = [m["id"] for m in providers["openai"]["models"]]
    _assert_contiguous_families(openai_ids, ("gpt-6", "4.1", "4o"))


def test_list_providers_includes_embedding_models(client):
    response = client.get("/providers")

    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}

    openai_embedding_ids = {m["id"] for m in providers["openai"]["embedding_models"]}
    assert openai_embedding_ids == {"text-embedding-3-small", "text-embedding-3-large"}

    assert providers["anthropic"]["embedding_models"] == []


def test_check_provider_catalog_queues_the_task_and_returns_task_id(client):
    mock_result = MagicMock()
    mock_result.id = "fake-task-id-123"

    with patch(
        "app.routers.providers_router.check_provider_model_catalog_task"
    ) as mock_task:
        mock_task.delay.return_value = mock_result
        response = client.post("/providers/check-catalog")

    assert response.status_code == 202
    assert response.json() == {"task_id": "fake-task-id-123", "status": "queued"}
    mock_task.delay.assert_called_once_with()


@pytest.mark.parametrize(
    ("celery_state", "status"),
    [
        ("PENDING", "pending"),
        ("STARTED", "running"),
        ("SUCCESS", "succeeded"),
        ("FAILURE", "failed"),
        ("SOMETHING_NEW", "pending"),
    ],
)
def test_get_provider_catalog_check_reports_task_state(client, celery_state, status):
    task_id = "8c6f1f0e-2b8f-4d5e-9a51-0d9f3c7a1b2c"
    with patch(
        "app.routers.providers_router.check_provider_model_catalog_task"
    ) as mock_task:
        mock_task.AsyncResult.return_value = MagicMock(
            state=celery_state, result=RuntimeError("provider secret detail")
        )
        response = client.get(f"/providers/check-catalog/{task_id}")

    assert response.status_code == 200
    assert response.json() == {"task_id": task_id, "status": status}
    assert "secret" not in response.text
    mock_task.AsyncResult.assert_called_once_with(task_id)


def test_get_provider_catalog_check_rejects_malformed_task_id(client):
    assert client.get("/providers/check-catalog/not-a-task").status_code == 422
