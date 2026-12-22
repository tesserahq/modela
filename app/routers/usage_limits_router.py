from fastapi import APIRouter, Depends, status
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate
from tessera_sdk.server.dependencies.auth import get_current_user

from app.auth.rbac import build_rbac_dependencies, infer_domain
from app.commands.usage_limits.delete_usage_limit_command import (
    DeleteUsageLimitCommand,
)
from app.commands.usage_limits.set_usage_limit_command import SetUsageLimitCommand
from app.db import DbSession
from app.exceptions.resource_not_found_error import ResourceNotFoundError
from app.models.model_config import ModelConfig
from app.models.usage_limit import UsageLimit, UsageLimitScope
from app.repositories.usage_limit_repository import UsageLimitRepository
from app.routers.utils.dependencies import get_model_config_by_id
from app.schemas.usage_limit import UsageLimitResponse, UsageLimitSet

router = APIRouter(prefix="/usage-limits", tags=["usage-limits"])
RBAC_RESOURCE = "usage_limit"
_rbac = build_rbac_dependencies(resource=RBAC_RESOURCE, domain_resolver=infer_domain)

_READ = [Depends(_rbac["read"]), Depends(get_current_user)]
_UPDATE = [Depends(_rbac["update"]), Depends(get_current_user)]
_DELETE = [Depends(_rbac["delete"]), Depends(get_current_user)]


def _existing(record: UsageLimit | None, target: str) -> UsageLimit:
    if record is None:
        raise ResourceNotFoundError(f"No usage limits set for {target}")
    return record


@router.get("", response_model=Page[UsageLimitResponse], dependencies=_READ)
def list_usage_limits(db: DbSession):
    return paginate(db, UsageLimitRepository(db).list_query())


@router.put("/global", response_model=UsageLimitResponse, dependencies=_UPDATE)
def set_global_usage_limit(payload: UsageLimitSet, db: DbSession):
    return SetUsageLimitCommand(db).execute(UsageLimitScope.GLOBAL, payload)


@router.delete("/global", status_code=status.HTTP_204_NO_CONTENT, dependencies=_DELETE)
def delete_global_usage_limit(db: DbSession):
    record = _existing(UsageLimitRepository(db).get_global(), "the global default")
    DeleteUsageLimitCommand(db).execute(record)


@router.put(
    "/projects/{project_id}",
    response_model=UsageLimitResponse,
    dependencies=_UPDATE,
)
def set_project_usage_limit(project_id: str, payload: UsageLimitSet, db: DbSession):
    return SetUsageLimitCommand(db).execute(
        UsageLimitScope.PROJECT, payload, project_id=project_id
    )


@router.delete(
    "/projects/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_DELETE,
)
def delete_project_usage_limit(project_id: str, db: DbSession):
    record = _existing(
        UsageLimitRepository(db).get_for_project(project_id),
        f"project '{project_id}'",
    )
    DeleteUsageLimitCommand(db).execute(record)


@router.put(
    "/model-configs/{id}",
    response_model=UsageLimitResponse,
    dependencies=_UPDATE,
)
def set_model_config_usage_limit(
    payload: UsageLimitSet,
    db: DbSession,
    config: ModelConfig = Depends(get_model_config_by_id),
):
    return SetUsageLimitCommand(db).execute(
        UsageLimitScope.MODEL_CONFIG, payload, model_config_id=config.id
    )


@router.delete(
    "/model-configs/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_DELETE,
)
def delete_model_config_usage_limit(
    db: DbSession, config: ModelConfig = Depends(get_model_config_by_id)
):
    record = _existing(
        UsageLimitRepository(db).get_for_model_config(config.id),
        f"ModelConfig '{config.slug}'",
    )
    DeleteUsageLimitCommand(db).execute(record)
