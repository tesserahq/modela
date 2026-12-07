"""Tests for SystemPromptService."""

import pytest

from app.exceptions.conflict_error import ConflictError
from app.repositories.system_prompt_repository import SystemPromptRepository


def test_get_system_prompt_by_name_found(db, setup_system_prompt):
    """get_system_prompt_by_name returns the prompt when it exists."""
    prompt = setup_system_prompt
    repo = SystemPromptRepository(db)
    found = repo.get_system_prompt_by_name(prompt.name)
    assert found is not None
    assert found.id == prompt.id
    assert found.name == prompt.name


def test_get_system_prompt_by_name_not_found(db):
    """get_system_prompt_by_name returns None for unknown name."""
    repo = SystemPromptRepository(db)
    assert repo.get_system_prompt_by_name("nonexistent") is None


def test_get_current_content_found(db):
    """get_current_content returns the current version content when prompt exists (uses seeded default)."""
    repo = SystemPromptRepository(db)
    content = repo.get_current_content("default")
    assert content is not None
    assert isinstance(content, str)


def test_get_current_content_not_found(db):
    """get_current_content returns None for unknown name."""
    repo = SystemPromptRepository(db)
    assert repo.get_current_content("nonexistent") is None


def test_get_versions_empty_for_unknown_name(db):
    """get_versions returns empty list for unknown prompt name."""
    repo = SystemPromptRepository(db)
    versions = repo.get_versions("nonexistent")
    assert versions == []


def test_get_versions_newest_first(db, setup_system_prompt_with_versions):
    """get_versions returns versions newest first (by version_number desc)."""
    prompt, created_versions = setup_system_prompt_with_versions
    repo = SystemPromptRepository(db)
    versions = repo.get_versions(prompt.name)
    assert len(versions) == 3
    assert versions[0].version_number == 3
    assert versions[1].version_number == 2
    assert versions[2].version_number == 1


def test_get_versions_pagination(db, setup_system_prompt_with_versions):
    """get_versions respects skip and limit."""
    prompt, _ = setup_system_prompt_with_versions
    repo = SystemPromptRepository(db)
    page1 = repo.get_versions(prompt.name, skip=0, limit=2)
    assert len(page1) == 2
    assert page1[0].version_number == 3
    assert page1[1].version_number == 2

    page2 = repo.get_versions(prompt.name, skip=2, limit=2)
    assert len(page2) == 1
    assert page2[0].version_number == 1


def test_create_version_first_version(db, faker):
    """create_version adds first version and sets it as current when prompt has no versions."""
    from app.models.system_prompt import SystemPrompt

    name = faker.slug() or "new-prompt"
    prompt = SystemPrompt(name=name)
    db.add(prompt)
    db.commit()
    db.refresh(prompt)

    repo = SystemPromptRepository(db)
    new_content = "New markdown content"
    version = repo.create_version(prompt.id, new_content, note="First")

    assert version is not None
    assert version.content == new_content
    assert version.version_number == 1
    assert version.note == "First"
    assert version.system_prompt_id == prompt.id

    db.refresh(prompt)
    assert prompt.current_version_id == version.id
    assert repo.get_current_content(name) == new_content


def test_create_version_second_version(db, setup_system_prompt):
    """create_version adds new version and updates current."""
    prompt = setup_system_prompt
    repo = SystemPromptRepository(db)
    new_content = "Updated system prompt"
    version = repo.create_version(prompt.id, new_content, note="Update")

    assert version is not None
    assert version.content == new_content
    assert version.version_number == 2
    assert version.note == "Update"

    assert repo.get_current_content(prompt.name) == new_content
    versions = repo.get_versions(prompt.name)
    assert len(versions) == 2
    assert versions[0].version_number == 2
    assert versions[0].content == new_content


def test_create_version_unknown_name_returns_none(db):
    """create_version returns None when prompt id does not exist."""
    from uuid import uuid4

    repo = SystemPromptRepository(db)
    version = repo.create_version(uuid4(), "content", note="x")
    assert version is None


def test_get_system_prompts_query(db, setup_system_prompt):
    """get_system_prompts_query returns a Select ordered by name."""

    repo = SystemPromptRepository(db)
    stmt = repo.get_system_prompts_query()
    prompts = db.execute(stmt).scalars().all()
    names = [p.name for p in prompts]
    assert names == sorted(names)
    assert setup_system_prompt.name in names


def test_get_system_prompt_by_id(db, setup_system_prompt):
    """get_system_prompt_by_id returns the prompt when it exists."""
    prompt = setup_system_prompt
    repo = SystemPromptRepository(db)
    found = repo.get_system_prompt_by_id(prompt.id)
    assert found is not None
    assert found.id == prompt.id


def test_create_prompt(db, faker):
    """create_prompt creates a new prompt with initial version."""
    repo = SystemPromptRepository(db)
    name = faker.slug() or "new"
    prompt = repo.create_prompt(name, initial_content="# Hello", note="First")
    assert prompt.id is not None
    assert prompt.name == name
    assert prompt.current_version_id is not None
    assert repo.get_current_content(name) == "# Hello"


def test_create_prompt_duplicate_name_raises(db, setup_system_prompt):
    """create_prompt raises ConflictError when name already exists."""
    repo = SystemPromptRepository(db)
    with pytest.raises(ConflictError, match="already exists"):
        repo.create_prompt(setup_system_prompt.name, initial_content="x")


def test_update_prompt_name(db, setup_system_prompt):
    """update_prompt_name renames the prompt."""
    prompt = setup_system_prompt
    old_name = prompt.name
    repo = SystemPromptRepository(db)
    updated = repo.update_prompt_name(old_name, new_name="renamed-prompt")
    assert updated is not None
    assert updated.name == "renamed-prompt"
    assert repo.get_system_prompt_by_name("renamed-prompt") is not None
    assert repo.get_system_prompt_by_name(old_name) is None


def test_update_prompt_name_not_found(db):
    """update_prompt_name returns None when prompt does not exist."""
    repo = SystemPromptRepository(db)
    assert repo.update_prompt_name("nonexistent", new_name="other") is None


def test_delete_prompt(db, setup_system_prompt):
    """delete_prompt removes the prompt and its versions."""
    name = setup_system_prompt.name
    repo = SystemPromptRepository(db)
    assert repo.delete_prompt(name) is True
    assert repo.get_system_prompt_by_name(name) is None
    assert repo.get_versions(name) == []


def test_delete_prompt_not_found(db):
    """delete_prompt returns False when prompt does not exist."""
    repo = SystemPromptRepository(db)
    assert repo.delete_prompt("nonexistent") is False
