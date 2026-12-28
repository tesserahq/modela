"""Service for system prompt and version CRUD; get current content, save new version."""

from __future__ import annotations

from typing import List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.exceptions.conflict_error import ConflictError
from app.models.system_prompt import SystemPrompt, SystemPromptVersion


class SystemPromptRepository:
    """Manages system prompts and their version history."""

    def __init__(self, db: DBSession) -> None:
        self.db = db

    def get_system_prompts_query(self):
        """Return a Select statement for system prompts (for use with paginate(db, query))."""
        return select(SystemPrompt).order_by(SystemPrompt.name)

    def get_system_prompt_by_name(self, name: str) -> Optional[SystemPrompt]:
        """Fetch a system prompt by name."""
        return self.db.query(SystemPrompt).filter(SystemPrompt.name == name).first()

    def get_system_prompt_by_id(self, prompt_id: UUID) -> Optional[SystemPrompt]:
        """Fetch a system prompt by id."""
        return self.db.query(SystemPrompt).filter(SystemPrompt.id == prompt_id).first()

    def _flush_unique_name(self, name: str) -> None:
        """Flush in a savepoint so a concurrent duplicate becomes a 409, not a 500."""
        try:
            with self.db.begin_nested():
                self.db.flush()
        except IntegrityError as exc:
            raise ConflictError(
                f"System prompt with name {name!r} already exists"
            ) from exc

    def create_prompt(
        self,
        name: str,
        initial_content: str = "",
        note: Optional[str] = None,
    ) -> SystemPrompt:
        """
        Create a new system prompt with an optional first version.
        Raises ConflictError if name already exists.
        """
        if self.get_system_prompt_by_name(name) is not None:
            raise ConflictError(f"System prompt with name {name!r} already exists")
        prompt = SystemPrompt(name=name)
        self.db.add(prompt)
        self._flush_unique_name(name)
        version = SystemPromptVersion(
            system_prompt_id=prompt.id,
            content=initial_content,
            version_number=1,
            note=note or "Initial version",
        )
        self.db.add(version)
        self.db.flush()
        prompt.current_version_id = version.id
        self.db.flush()
        self.db.refresh(prompt)
        return prompt

    def update_prompt_name(self, name: str, new_name: str) -> Optional[SystemPrompt]:
        """
        Rename a system prompt. Returns the updated prompt or None if not found.
        Raises ConflictError if new_name is already used by another prompt.
        """
        prompt = self.get_system_prompt_by_name(name)
        if prompt is None:
            return None
        if new_name != name and self.get_system_prompt_by_name(new_name) is not None:
            raise ConflictError(f"System prompt with name {new_name!r} already exists")
        setattr(prompt, "name", new_name)
        self._flush_unique_name(new_name)
        self.db.refresh(prompt)
        return prompt

    def update_prompt_name_by_id(
        self, prompt_id: UUID, new_name: str
    ) -> Optional[SystemPrompt]:
        """
        Rename a system prompt by id. Returns the updated prompt or None if not found.
        Raises ConflictError if new_name is already used by another prompt.
        """
        prompt = self.get_system_prompt_by_id(prompt_id)
        if prompt is None:
            return None
        if (
            prompt.name != new_name
            and self.get_system_prompt_by_name(new_name) is not None
        ):
            raise ConflictError(f"System prompt with name {new_name!r} already exists")
        setattr(prompt, "name", new_name)
        self._flush_unique_name(new_name)
        self.db.refresh(prompt)
        return prompt

    def delete_prompt(self, name: str) -> bool:
        """Delete a system prompt and all its versions. Returns True if deleted."""
        prompt = self.get_system_prompt_by_name(name)
        if prompt is None:
            return False
        self.db.delete(prompt)
        self.db.flush()
        return True

    def delete_prompt_by_id(self, prompt_id: UUID) -> bool:
        """Delete a system prompt and all its versions by id. Returns True if deleted."""
        prompt = self.get_system_prompt_by_id(prompt_id)
        if prompt is None:
            return False
        self.db.delete(prompt)
        self.db.flush()
        return True

    def get_current_content(self, name: str) -> Optional[str]:
        """
        Return the content of the current version for the given prompt name.
        Returns None if the prompt does not exist or has no current version.
        """
        prompt = self.get_system_prompt_by_name(name)
        if prompt is None or prompt.current_version_id is None:
            return None
        version = (
            self.db.query(SystemPromptVersion)
            .filter(SystemPromptVersion.id == prompt.current_version_id)
            .first()
        )
        if version is None:
            return None
        return str(version.content)

    def get_versions(
        self,
        name: str,
        skip: int = 0,
        limit: int = 100,
    ) -> List[SystemPromptVersion]:
        """List versions for the given prompt name, newest first."""
        prompt = self.get_system_prompt_by_name(name)
        if prompt is None:
            return []
        return (
            self.db.query(SystemPromptVersion)
            .filter(SystemPromptVersion.system_prompt_id == prompt.id)
            .order_by(SystemPromptVersion.version_number.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_versions_query(self, name: str):
        """Return a Select statement for versions of the given prompt (for use with paginate(db, query)).

        Returns an empty-result statement if the prompt does not exist.
        """
        prompt = self.get_system_prompt_by_name(name)
        if prompt is None:
            return select(SystemPromptVersion).where(False)
        return (
            select(SystemPromptVersion)
            .where(SystemPromptVersion.system_prompt_id == prompt.id)
            .order_by(SystemPromptVersion.version_number.desc())
        )

    def get_current_content_by_id(self, prompt_id: UUID) -> Optional[str]:
        """Return the current version content for the given prompt UUID."""
        current = self.get_current_by_id(prompt_id)
        return current[0] if current else None

    def get_current_by_id(self, prompt_id: UUID) -> Optional[tuple[str, str]]:
        """Return the current version's content and label (`<name>@<version number>`)."""
        prompt = self.get_system_prompt_by_id(prompt_id)
        if prompt is None or prompt.current_version_id is None:
            return None
        version = (
            self.db.query(SystemPromptVersion)
            .filter(SystemPromptVersion.id == prompt.current_version_id)
            .first()
        )
        if version is None:
            return None
        return str(version.content), f"{prompt.name}@{version.version_number}"

    def is_referenced_by_model_config(self, prompt_id: UUID) -> bool:
        """Return True if any ModelConfig (including soft-deleted) references this system prompt.

        Must include soft-deleted rows because the DB-level RESTRICT constraint applies to all
        rows regardless of deleted_at.
        """
        from app.models.model_config import ModelConfig

        return (
            self.db.query(ModelConfig)
            .execution_options(skip_soft_delete_filter=True)
            .filter(ModelConfig.system_prompt_id == prompt_id)
            .first()
        ) is not None

    def get_current_version_display(
        self, name: str
    ) -> Optional[tuple[SystemPromptVersion, SystemPrompt]]:
        """
        Return (version, prompt) for the current version of the given prompt.
        Returns None if the prompt does not exist or has no current version.
        """
        prompt = self.get_system_prompt_by_name(name)
        if prompt is None or prompt.current_version_id is None:
            return None
        version = (
            self.db.query(SystemPromptVersion)
            .filter(SystemPromptVersion.id == prompt.current_version_id)
            .first()
        )
        if version is None:
            return None
        return version, prompt

    def create_version(
        self,
        prompt_id: UUID,
        content: str,
        note: Optional[str] = None,
    ) -> Optional[SystemPromptVersion]:
        """
        Create a new version for the given prompt id and set it as current.
        Returns the new version, or None if the prompt does not exist.
        """
        prompt = self.get_system_prompt_by_id(prompt_id)
        if prompt is None:
            return None

        next_version = 1
        latest = (
            self.db.query(SystemPromptVersion)
            .filter(SystemPromptVersion.system_prompt_id == prompt.id)
            .order_by(SystemPromptVersion.version_number.desc())
            .limit(1)
            .first()
        )
        if latest is not None:
            next_version = int(latest.version_number) + 1

        version = SystemPromptVersion(
            system_prompt_id=prompt.id,
            content=content,
            version_number=next_version,
            note=note,
        )
        self.db.add(version)
        self.db.flush()  # get version.id

        prompt.current_version_id = version.id
        self.db.flush()
        self.db.refresh(version)
        return version
