import os
from contextlib import contextmanager
from app.config import get_settings
import pytest
import logging
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from fastapi import Request
from fastapi.security import HTTPAuthorizationCredentials
from app.db import get_db, get_session_scope, use_utc_sessions
from tessera_sdk.testing import execution_boundary as sdk_execution_boundary
from tessera_sdk.testing import managed_db_override
from tessera_sdk.infra.transactions import bind_session
from unittest.mock import patch
from starlette.middleware.base import BaseHTTPMiddleware
from alembic import command
from alembic.config import Config
from faker import Faker
from tessera_sdk.server.dependencies.auth import get_current_user

# Set credential key for tests before any app import (fallback when .env not loaded)
if "CREDENTIAL_MASTER_KEY" not in os.environ and "FERNET_KEY" not in os.environ:
    os.environ["CREDENTIAL_MASTER_KEY"] = "RrAy78H8PevHw9EJ3a0OZgrHp8RABeXRQQGajzO5NQc="


# Patch authorize BEFORE importing create_app (which imports routers)
def mock_authorize(*args, **kwargs):
    """
    Mock authorize function that returns a dependency always returning True.
    This mocks tessera_sdk.server.dependencies.authorization.authorize globally.
    """

    async def always_authorized():
        return True

    return always_authorized


# Start the patch at module level before any routers are imported
_authorize_patcher = patch(
    "tessera_sdk.server.dependencies.authorization.authorize", mock_authorize
)
_authorize_patcher.start()

from app.main import create_app

pytest_plugins = [
    "tests.fixtures.user_fixtures",
    "tests.fixtures.system_prompt_fixtures",
    "tests.fixtures.credential_fixtures",
]

logger = logging.getLogger(__name__)
settings = get_settings()


def ensure_test_database():
    """Ensure the test database exists."""

    # Connect to default postgres database
    default_url = settings.database_url.replace("/modela_test", "/postgres")
    engine = create_engine(default_url, isolation_level="AUTOCOMMIT")
    conn = engine.connect()

    logger.debug(f"Connected to PostgreSQL database: {default_url}")

    # Check if test database exists
    result = conn.execute(
        text("SELECT 1 FROM pg_database WHERE datname = 'modela_test'")
    )
    if not result.scalar():
        logger.debug("Creating test database...")
        conn.execute(text("CREATE DATABASE modela_test"))
    else:
        logger.debug("Test database already exists")

    conn.close()
    engine.dispose()


def drop_test_database():
    """Drop the test database."""
    # Connect to default postgres database (not the test database)
    default_url = settings.database_url.replace("/modela_test", "/postgres")
    engine = create_engine(default_url, isolation_level="AUTOCOMMIT")
    conn = engine.connect()

    # Terminate all connections to the test database
    conn.execute(text("""
        SELECT pg_terminate_backend(pid) 
        FROM pg_stat_activity 
        WHERE datname = 'modela_test' AND pid <> pg_backend_pid()
    """))

    # Drop the test database
    conn.execute(text("DROP DATABASE IF EXISTS modela_test"))
    conn.close()
    engine.dispose()


@pytest.fixture(scope="session")
def engine():
    # Ensure test database exists
    ensure_test_database()

    # Create PostgreSQL engine for testing
    engine = create_engine(settings.database_url)
    use_utc_sessions(engine)

    logger.debug("Running migrations...")

    # Set up alembic configuration for testing
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", settings.database_url)

    # Run migrations to create tables
    command.upgrade(alembic_cfg, "head")
    logger.debug("Migrations completed successfully")

    yield engine

    logger.debug("Dropping test database...")
    # Drop the entire test database
    drop_test_database()
    logger.debug("Test database dropped successfully")

    engine.dispose()


@pytest.fixture(scope="function")
def db(engine):
    # Create a new database session for each test
    connection = engine.connect()
    transaction = connection.begin()

    # Bind an individual Session to the connection. "create_savepoint" makes
    # the session's commit/rollback act on a savepoint, so a rollback inside
    # the code under test does not discard fixture data.
    Session = sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
    session = Session()

    yield session

    # Clean up after each test
    session.close()

    # rollback - everything that happened with the
    # Session above (including calls to commit())
    # is rolled back.
    transaction.rollback()

    # return connection to the Engine
    connection.close()


@pytest.fixture(scope="function")
def execution_boundary(db):
    """Run code the way an entry point does (app.db.session_scope): commit
    on success, roll back on error. Fixture data staged before entering is
    committed first, so a rollback only undoes the code under test."""
    return lambda: sdk_execution_boundary(db)


@pytest.fixture(scope="function")
def short_sessions(db):
    """Session factory for code that opens its own short sessions
    (app.db.ShortSessions). Like production, each scope is a separate session
    that commits and closes, so ORM objects it returns are detached; it runs
    on the test connection, so it sees fixture data and the test rolls it
    back. Fixture data staged in ``db`` is committed first."""
    connection = db.connection()
    factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint")

    @contextmanager
    def scope():
        db.commit()
        session = factory()
        try:
            with bind_session(session):
                yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return scope


@pytest.fixture(scope="function")
def faker():
    """Create a Faker instance for generating test data."""
    return Faker()


@pytest.fixture(scope="function")
def auth_token():
    """Create a mock authorization token for testing."""
    return "mock_token"


def create_client_fixture(user_fixture_name):
    """Helper function to create client fixtures with different users."""

    @pytest.fixture(scope="function")
    def client_fixture(db, short_sessions, request):
        """Create a FastAPI test client with overridden database dependency and auth."""

        # Get the user from the specified fixture
        test_user = request.getfixturevalue(user_fixture_name)

        # Create app with testing mode ON (no auth middleware)
        logger.debug("Creating app with testing mode ON")
        app = create_app(testing=True, auth_middleware=MockAuthenticationMiddleware)

        # Store the test user in the app state so it can be accessed by the mock dependency
        app.state.test_user = test_user

        def override_get_current_user():
            """Override get_current_user to return the test user."""
            return test_user

        # Override dependencies
        # Same contract as app.db.get_db, bound to the test session (which the
        # db fixture closes).
        app.dependency_overrides[get_db] = managed_db_override(db)
        app.dependency_overrides[get_session_scope] = lambda: short_sessions
        app.dependency_overrides[get_current_user] = override_get_current_user

        # Create test client with auth headers
        test_client = TestClient(app)

        # Add default authorization header to all requests
        test_client.headers.update({"Authorization": "Bearer mock_token"})

        yield test_client

        # Clean up
        delattr(app.state, "test_user")
        app.dependency_overrides.clear()  # Clear overrides after test

    return client_fixture


# Create client fixtures using the helper function
client = create_client_fixture("setup_user")
client_another_user = create_client_fixture("setup_another_user")
client_test_user = create_client_fixture("test_user")


class MockAuthenticationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        # Inject a fake user directly into request.state
        request.state.user = getattr(request.app.state, "test_user", None)
        return await call_next(request)


def mock_verify_token_dependency(
    request: Request,
    token: HTTPAuthorizationCredentials = None,
    db_session=None,
):
    """Mock the verify_token_dependency to bypass JWT verification."""
    # Get the test user from the app state
    user = getattr(request.app.state, "test_user", None)
    logger.debug(f"mock_verify_token_dependency: {user}")
    if user is None:
        raise Exception("Test user not found in app state")
    request.state.user = user

    return user
