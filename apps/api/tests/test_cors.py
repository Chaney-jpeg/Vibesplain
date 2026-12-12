from fastapi.testclient import TestClient

from vibesplain.main import app


def test_api_accepts_browser_preflight_requests() -> None:
    response = TestClient(app).options(
        "/api/v1/assistant/session",
        headers={
            "Origin": "https://vibesplain-web.onrender.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-openai-api-key",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "POST" in response.headers["access-control-allow-methods"]
