import uuid
from fastapi import APIRouter, Depends

from app.auth.rbac import build_rbac_dependencies, infer_project
from app.commands.scan.create_scan_command import CreateScanCommand
from app.db import ShortSessions
from app.inference.attribution import CallAttribution
from app.routers.utils.dependencies import get_call_attribution
from app.schemas.scan import ScanFileRequest, ScanResponse
from tessera_sdk.server.dependencies.auth import get_current_user

router = APIRouter(tags=["scan"])
RBAC_RESOURCE = "scan"
_rbac = build_rbac_dependencies(resource=RBAC_RESOURCE, project_resolver=infer_project)


@router.post(
    "/scan/file",
    response_model=ScanResponse,
    dependencies=[Depends(_rbac["create"])],
)
async def scan_file(
    payload: ScanFileRequest,
    sessions: ShortSessions,
    project_id: str = Depends(infer_project),
    current_user=Depends(get_current_user),
    attribution: CallAttribution = Depends(get_call_attribution),
):
    request_id = str(uuid.uuid4())
    return await CreateScanCommand(sessions).execute_file(
        file_url=payload.file_url,
        mime_type=payload.mime_type,
        model_slug=payload.model,
        project_id=project_id,
        request_id=request_id,
        user_id=current_user.id,
        attribution=attribution,
        catalog=payload.catalog,
    )
