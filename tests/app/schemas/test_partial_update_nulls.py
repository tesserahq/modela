import pytest
from pydantic import ValidationError

from app.schemas.credential import CredentialUpdate
from app.schemas.knowledge_document import KnowledgeDocumentUpdate
from app.schemas.mcp_server import MCPServerUpdate
from app.schemas.model_config import ModelConfigUpdate
from app.schemas.system_prompt import SystemPromptUpdate

NON_NULLABLE = [
    (ModelConfigUpdate, "slug"),
    (ModelConfigUpdate, "name"),
    (ModelConfigUpdate, "provider"),
    (ModelConfigUpdate, "model"),
    (ModelConfigUpdate, "config_type"),
    (ModelConfigUpdate, "is_default"),
    (ModelConfigUpdate, "expose_events"),
    (ModelConfigUpdate, "log_content"),
    (ModelConfigUpdate, "strict_output"),
    (MCPServerUpdate, "server_id"),
    (MCPServerUpdate, "name"),
    (MCPServerUpdate, "url"),
    (MCPServerUpdate, "enabled"),
    (MCPServerUpdate, "tool_cache_ttl_seconds"),
    (CredentialUpdate, "name"),
    (CredentialUpdate, "fields"),
    (SystemPromptUpdate, "name"),
    (SystemPromptUpdate, "content"),
    (KnowledgeDocumentUpdate, "title"),
    (KnowledgeDocumentUpdate, "raw_content"),
]

NULLABLE = [
    (ModelConfigUpdate, "system_prompt_id"),
    (ModelConfigUpdate, "temperature"),
    (ModelConfigUpdate, "max_tokens"),
    (ModelConfigUpdate, "top_p"),
    (ModelConfigUpdate, "output_schema"),
    (ModelConfigUpdate, "params"),
    (ModelConfigUpdate, "max_tool_rounds"),
    (ModelConfigUpdate, "enabled_tools"),
    (MCPServerUpdate, "credential_id"),
    (MCPServerUpdate, "tool_prefix"),
    (MCPServerUpdate, "extended_info"),
]


@pytest.mark.parametrize(("schema", "field"), NON_NULLABLE)
def test_explicit_null_is_rejected_for_non_nullable_fields(schema, field):
    with pytest.raises(ValidationError, match=f"{field} cannot be null"):
        schema.model_validate({field: None})


@pytest.mark.parametrize(("schema", "field"), NULLABLE)
def test_explicit_null_still_clears_nullable_fields(schema, field):
    update = schema.model_validate({field: None})
    assert update.model_dump(exclude_unset=True) == {field: None}


def test_system_prompt_note_still_accepts_null():
    update = SystemPromptUpdate.model_validate({"content": "x", "note": None})
    assert update.model_dump(exclude_unset=True) == {"content": "x", "note": None}


@pytest.mark.parametrize(
    "schema",
    [ModelConfigUpdate, MCPServerUpdate, CredentialUpdate, KnowledgeDocumentUpdate],
)
def test_omitted_fields_remain_unset(schema):
    assert schema.model_validate({}).model_dump(exclude_unset=True) == {}
