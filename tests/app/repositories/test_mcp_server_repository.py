"""Tests for MCPServerService."""

import pytest

from app.exceptions.conflict_error import ConflictError
from app.repositories.mcp_server_repository import MCPServerRepository
from app.schemas.mcp_server import MCPServerCreate, MCPServerUpdate


def test_create_mcp_server_with_nullable_credential_id(db):
    """Create MCP server with credential_id=None."""
    repo = MCPServerRepository(db)
    created = repo.create_mcp_server(
        MCPServerCreate(
            server_id="linden",
            name="Linden MCP",
            url="https://api.mylinden.family/mcp",
            credential_id=None,
            tool_prefix="linden",
            tool_cache_ttl_seconds=300,
            enabled=True,
            extended_info={"region": "global"},
        )
    )
    assert created.id is not None
    assert created.server_id == "linden"
    assert created.credential_id is None
    assert created.extended_info == {"region": "global"}


def test_create_mcp_server_duplicate_server_id_fails(db):
    """Creating duplicate server_id raises ConflictError."""
    repo = MCPServerRepository(db)
    payload = MCPServerCreate(
        server_id="linden",
        name="Linden MCP",
        url="https://api.mylinden.family/mcp",
    )
    repo.create_mcp_server(payload)
    with pytest.raises(ConflictError, match="already exists"):
        repo.create_mcp_server(payload)


def test_update_mcp_server_can_set_credential_id_to_none(db, setup_credential):
    """Updating with credential_id=None clears credential binding."""
    repo = MCPServerRepository(db)
    created = repo.create_mcp_server(
        MCPServerCreate(
            server_id="linden",
            name="Linden MCP",
            url="https://api.mylinden.family/mcp",
            credential_id=setup_credential.id,
        )
    )
    updated = repo.update_mcp_server(
        created.id,
        MCPServerUpdate(
            name="Linden MCP Updated",
            credential_id=None,
        ),
    )
    assert updated is not None
    assert updated.name == "Linden MCP Updated"
    assert updated.credential_id is None


def test_get_enabled_servers_returns_only_enabled(db):
    """get_enabled_servers returns only enabled servers, ordered by server_id."""
    repo = MCPServerRepository(db)
    repo.create_mcp_server(
        MCPServerCreate(
            server_id="alpha",
            name="Alpha",
            url="https://alpha.example/mcp",
            enabled=True,
        )
    )
    repo.create_mcp_server(
        MCPServerCreate(
            server_id="bravo",
            name="Bravo",
            url="https://bravo.example/mcp",
            enabled=False,
        )
    )
    repo.create_mcp_server(
        MCPServerCreate(
            server_id="charlie",
            name="Charlie",
            url="https://charlie.example/mcp",
            enabled=True,
        )
    )
    enabled = repo.get_enabled_servers()
    assert len(enabled) == 2
    assert [s.server_id for s in enabled] == ["alpha", "charlie"]
