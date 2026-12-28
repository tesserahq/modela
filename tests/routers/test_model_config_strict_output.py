"""`strict_output`: the provider's strict mode is used only when asked for (#178)."""

from uuid import uuid4

import pytest


@pytest.fixture
def payload():
    return {
        "slug": f"strict-output-{uuid4().hex[:8]}",
        "name": "Strict output",
        "provider": "anthropic",
        "model": "claude-sonnet-5",
    }


def test_it_is_off_unless_asked_for(client, payload):
    created = client.post("/model-configs", json=payload)

    assert created.status_code == 201
    assert created.json()["strict_output"] is False


def test_it_can_be_turned_on_and_off(client, payload):
    created = client.post("/model-configs", json={**payload, "strict_output": True})
    assert created.json()["strict_output"] is True

    url = f"/model-configs/{created.json()['id']}"
    assert client.put(url, json={"name": "Renamed"}).json()["strict_output"] is True

    client.put(url, json={"strict_output": False})
    assert client.get(url).json()["strict_output"] is False
