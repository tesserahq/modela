"""Who a model call is for, stored with its usage (`completion_requests`).

A caller names itself through optional headers, so cost can be explained per
job, per prompt and per (anonymous) account. Nothing here changes what the
model is asked or answers.
"""

from dataclasses import dataclass, replace
from typing import Self

JOB_HEADER = "X-Modela-Job"
PROMPT_VERSION_HEADER = "X-Modela-Prompt-Version"
ACCOUNT_HASH_HEADER = "X-Modela-Account-Hash"

JOB_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,99}$"
PROMPT_VERSION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,99}$"
# A SHA-256 (or HMAC-SHA-256) in hex. Anything else is refused, so an account
# id sent by mistake is never stored.
ACCOUNT_HASH_PATTERN = r"^[0-9a-f]{64}$"


@dataclass(frozen=True)
class CallAttribution:
    # The caller's job, for example `playbook-generate`.
    job: str | None = None
    # The version of the prompt that ran: the caller's own when it names one,
    # else the ModelConfig's system prompt, as `<name>@<version number>`.
    prompt_version: str | None = None
    account_hash: str | None = None

    def with_config_prompt(self, version: str | None) -> Self:
        """Fill in the ModelConfig's prompt version unless the caller named its own."""
        if self.prompt_version is not None or version is None:
            return self
        return replace(self, prompt_version=version)
