"""Record why a structured answer was rejected, without its content.

A rejected answer costs a second, larger model request, so the reason has to be
visible. Answers can hold personal data: only validation error types and the
schema's own field paths are logged, never values or messages.
"""

from collections import Counter

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    RetryFeedbackPart,
    RetryInfo,
    ToolReturnPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_core import ValidationError

from app.infra.logging_config import get_logger

logger = get_logger()

_MAX_REASONS = 10

# A rejected output tool call is that call's own result; an answer given any
# other way (text, native output) has no call and comes back as feedback.
RejectedOutput = RetryFeedbackPart | ToolReturnPart


def output_retries(
    messages: list[ModelMessage], parameters: ModelRequestParameters
) -> list[RejectedOutput]:
    """The rejected structured answers this request asks the model to redo.

    Retries of ordinary tool calls are left out.
    """
    output_tools = {tool.name for tool in parameters.output_tools}
    if not output_tools or not messages or not isinstance(messages[-1], ModelRequest):
        return []
    return [
        part
        for part in messages[-1].parts
        if isinstance(part, RetryFeedbackPart)
        or (
            isinstance(part, ToolReturnPart)
            and part.outcome == "retried"
            and part.tool_name in output_tools
        )
    ]


def retry_from(error: BaseException) -> RejectedOutput | None:
    """The rejection behind an error raised once retries ran out, if any."""
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, ValidationError):
            return RetryFeedbackPart(
                content=cause.errors(include_url=False, include_context=False),
                retry=RetryInfo(cause="validation_error"),
            )
        retry = getattr(cause, "tool_retry", None)
        if isinstance(retry, RejectedOutput):
            return retry
        cause = cause.__cause__
    return None


def rejection_reasons(retry: RejectedOutput) -> str:
    """For example ``list_type at ideas; missing at ideas.*.year (x8)``."""
    if isinstance(retry.content, str):
        # Free text written for the model; it can quote the answer.
        return "not a structured answer"
    counts = Counter(
        f"{error['type']} at {_path(error['loc'])}" for error in retry.content
    )
    reasons = [
        reason if count == 1 else f"{reason} (x{count})"
        for reason, count in counts.most_common(_MAX_REASONS)
    ]
    if len(counts) > _MAX_REASONS:
        reasons.append(f"and {len(counts) - _MAX_REASONS} more")
    return "; ".join(reasons)


def log_rejected_output(
    config_slug: str, retry: RejectedOutput, *, final: bool = False
) -> None:
    logger.warning(
        "Structured answer rejected for ModelConfig %s, %s: %s",
        config_slug,
        "no retries left" if final else "asking again",
        rejection_reasons(retry),
    )


def _path(loc: tuple[int | str, ...]) -> str:
    # List positions are merged so one mistake repeated per item is one reason.
    return ".".join("*" if isinstance(key, int) else key for key in loc) or "(root)"
