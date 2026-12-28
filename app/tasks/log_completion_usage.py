from typing import Optional
from uuid import UUID
from app.infra.celery_app import celery_app
from app.infra.logging_config import get_logger
from app.db import session_scope
from app.services.pricing import estimate_cost

logger = get_logger("log_completion_usage")


@celery_app.task
def log_completion_usage(
    *,
    request_id: str,
    project_id: str,
    model_config_slug: str,
    provider: str,
    model: str,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    finish_reason: Optional[str],
    latency_ms: Optional[int] = None,
    created_by_id: Optional[str] = None,
    job: Optional[str] = None,
    prompt_version: Optional[str] = None,
    account_hash: Optional[str] = None,
) -> None:
    from app.repositories.completion_request_repository import (
        CompletionRequestRepository,
    )
    from app.schemas.completion_request import CompletionRequestCreate

    try:
        cost = estimate_cost(provider, model, input_tokens or 0, output_tokens or 0)

        with session_scope() as db:
            CompletionRequestRepository(db).create(
                CompletionRequestCreate(
                    request_id=request_id,
                    project_id=project_id,
                    model_config_slug=model_config_slug,
                    provider=provider,
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    finish_reason=finish_reason,
                    latency_ms=latency_ms,
                    cost_estimate_usd=cost,
                    created_by_id=UUID(created_by_id) if created_by_id else None,
                    job=job,
                    prompt_version=prompt_version,
                    account_hash=account_hash,
                )
            )
    except Exception as exc:
        logger.error(f"Failed to log completion usage: {exc}", exc_info=True)
        raise
