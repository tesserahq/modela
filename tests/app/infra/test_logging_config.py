import logging

import pytest

import app.infra.logging_config  # noqa: F401 - sets the levels on import


@pytest.mark.parametrize("name", ["httpx", "httpcore", "httpx2", "httpcore2"])
def test_http_clients_do_not_log_requests(name):
    assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING
