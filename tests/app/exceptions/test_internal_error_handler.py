from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.exceptions.handlers import register_exception_handlers


def test_unhandled_error_response_does_not_leak_details():
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("SELECT secret FROM credentials WHERE token='s3cr3t'")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {
        "code": 500,
        "message": "Internal server error",
        "data": "",
    }
    assert "s3cr3t" not in response.text
    assert "Traceback" not in response.text
