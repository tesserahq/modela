from __future__ import annotations

from typing import Annotated
from uuid import UUID
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from app.models.mcp_server import MCPServer

from app.db import DbSession
from app.inference.attribution import (
    ACCOUNT_HASH_HEADER,
    ACCOUNT_HASH_PATTERN,
    JOB_HEADER,
    JOB_PATTERN,
    PROMPT_VERSION_HEADER,
    PROMPT_VERSION_PATTERN,
    CallAttribution,
)
from app.models.completion_request import CompletionRequest
from app.models.knowledge_document import KnowledgeDocument
from app.models.model_config import ModelConfig
from app.repositories.completion_request_repository import CompletionRequestRepository
from app.repositories.knowledge_document_repository import KnowledgeDocumentRepository
from app.repositories.mcp_server_repository import MCPServerRepository
from app.repositories.model_config_repository import ModelConfigRepository
from app.exceptions.resource_not_found_error import ResourceNotFoundError


def get_call_attribution(
    job: Annotated[
        str | None,
        Header(
            alias=JOB_HEADER,
            pattern=JOB_PATTERN,
            description="The caller's job, to sum cost by.",
        ),
    ] = None,
    prompt_version: Annotated[
        str | None,
        Header(
            alias=PROMPT_VERSION_HEADER,
            pattern=PROMPT_VERSION_PATTERN,
            description=(
                "Version of the caller's own prompt. Without it, the "
                "ModelConfig's system prompt version is recorded."
            ),
        ),
    ] = None,
    account_hash: Annotated[
        str | None,
        Header(
            alias=ACCOUNT_HASH_HEADER,
            pattern=ACCOUNT_HASH_PATTERN,
            description="Opaque SHA-256 hex of the caller's account, never its id.",
        ),
    ] = None,
) -> CallAttribution:
    """Who the call is for, from the caller's optional headers; a malformed one is a 422."""
    return CallAttribution(
        job=job, prompt_version=prompt_version, account_hash=account_hash
    )


def get_model_config_by_id(
    id: UUID,
    db: DbSession,
) -> ModelConfig:
    model_config = ModelConfigRepository(db).get_by_id(id)
    if model_config is None:
        raise ResourceNotFoundError(f"ModelConfig '{id}' not found")
    return model_config


def get_knowledge_document_by_id(
    id: UUID,
    db: DbSession,
) -> KnowledgeDocument:
    document = KnowledgeDocumentRepository(db).get_by_id(id)
    if document is None:
        raise ResourceNotFoundError(f"KnowledgeDocument '{id}' not found")
    return document


def get_completion_request_by_id(
    id: UUID,
    db: DbSession,
) -> CompletionRequest:
    record = CompletionRequestRepository(db).get_by_id(id)
    if record is None:
        raise ResourceNotFoundError(f"CompletionRequest '{id}' not found")
    return record


def get_mcp_server_by_id(
    id: UUID,
    db: DbSession,
) -> MCPServer:
    """FastAPI dependency to get an MCP server by ID."""
    mcp_server = MCPServerRepository(db).get_mcp_server(id)
    if mcp_server is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    return mcp_server
