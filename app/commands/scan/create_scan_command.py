import logging
from functools import partial
from uuid import UUID

from fastapi.concurrency import run_in_threadpool
from opentelemetry import trace
from pydantic_ai.messages import DocumentUrl, ImageUrl

from app.commands.completions.schema_to_model import schema_to_model
from app.commands.load_model_config import load_model_config
from app.commands.scan.document_types import (
    DOCUMENT_TYPE,
    PROPOSED_TYPE,
    catalog_instructions,
    resolve_document_type,
    with_document_type,
)
from app.db import SessionFactory
from app.exceptions.invalid_parameter_error import InvalidParameterError
from app.exceptions.resource_not_found_error import ResourceNotFoundError
from app.inference import AgentRunner, build_model
from app.inference.attribution import CallAttribution
from app.infra.telemetry import safe_instrument_span
from app.repositories.model_config_repository import ModelConfigRepository
from app.schemas.scan import DocumentTypeCatalog, ScanResponse
from app.services.usage_limits import UsageLimitGuard
from app.utils.url_validation import validate_file_url

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)

_IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def _make_content_part(url: str, mime_type: str) -> ImageUrl | DocumentUrl:
    if mime_type in _IMAGE_MIME_TYPES:
        return ImageUrl(url=url, media_type=mime_type)
    return DocumentUrl(url=url, media_type=mime_type)


_DEFAULT_SYSTEM_PROMPT = (
    "Extract the requested fields from the document. "
    "Return only the structured data specified in the schema."
)


class CreateScanCommand:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    async def execute_file(
        self,
        file_url: str,
        mime_type: str,
        model_slug: str | None,
        project_id: str,
        request_id: str,
        *,
        user_id: UUID,
        attribution: CallAttribution | None = None,
        catalog: DocumentTypeCatalog | None = None,
    ) -> ScanResponse:
        with safe_instrument_span(
            tracer,
            "scan.file",
            attributes={"scan.mime_type": mime_type},
        ) as span:
            config, resolved_system_prompt, prompt_version = await run_in_threadpool(
                load_model_config,
                self._sessions,
                partial(self._resolve_config, model_slug=model_slug),
            )
            span.set_attribute("modela.model_config.slug", config.slug)
            span.set_attribute("gen_ai.provider.name", config.provider)
            span.set_attribute("gen_ai.request.model", config.model)

            validate_file_url(file_url)

            if not config.output_schema:
                raise InvalidParameterError(
                    f"ModelConfig '{config.slug}' has no output_schema configured. "
                    "Set an output_schema on the ModelConfig before using the scan endpoint."
                )

            output_schema = config.output_schema
            if catalog is not None:
                output_schema = with_document_type(output_schema)
            output_type = schema_to_model(output_schema)
            await UsageLimitGuard(self._sessions).check(config, project_id)
            model = build_model(
                config,
                project_id,
                request_id,
                user_id=user_id,
                attribution=(attribution or CallAttribution()).with_config_prompt(
                    prompt_version
                ),
            )

            system_prompt_content = resolved_system_prompt or _DEFAULT_SYSTEM_PROMPT

            user_prompt = [
                "Please extract the requested information from the following document.",
                _make_content_part(file_url, mime_type),
            ]
            if catalog is not None:
                user_prompt.insert(1, catalog_instructions(catalog))

            result = await AgentRunner(model).run(
                user_prompt,
                system_prompt=system_prompt_content,
                output_type=output_type,
            )

            data = result.output
            if catalog is not None:
                data = resolve_document_type(data, catalog)
                proposed = data[PROPOSED_TYPE] is not None
                span.set_attribute("scan.document_type.proposed", proposed)
                # A proposed key was written from the document: keep it out of traces.
                if not proposed:
                    span.set_attribute("scan.document_type", data[DOCUMENT_TYPE])

            logger.info(
                "scan complete",
                extra={
                    "request_id": request_id,
                    "config_slug": config.slug,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                },
            )

            return ScanResponse(
                data=data,
                model=config.slug,
                request_id=request_id,
            )

    @staticmethod
    def _resolve_config(repo: ModelConfigRepository, model_slug: str | None):
        if model_slug:
            config = repo.get_by_slug(model_slug)
            if config is None:
                raise ResourceNotFoundError(f"ModelConfig '{model_slug}' not found")
            return config
        config = repo.get_default_for_type("scan")
        if config is None:
            raise ResourceNotFoundError("No default 'scan' ModelConfig is configured")
        return config
