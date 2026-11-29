import httpx
import pytest

from app.services import model_client


@pytest.mark.parametrize(
    ("upstream", "model_status"),
    [
        pytest.param(httpx.Response(200, json={"status": "ok"}), "ok", id="ok"),
        pytest.param(httpx.Response(200, json=[]), "error", id="array"),
        pytest.param(
            httpx.Response(
                200, content=b"null", headers={"Content-Type": "application/json"}
            ),
            "error",
            id="null",
        ),
        pytest.param(httpx.Response(200, json="ok"), "error", id="string"),
        pytest.param(httpx.Response(200, json={}), "error", id="missing-status"),
        pytest.param(
            httpx.Response(200, json={"status": "degraded"}), "error", id="degraded"
        ),
        pytest.param(httpx.Response(200, text="<html>error</html>"), "unreachable", id="non-json"),
        pytest.param(httpx.Response(503, json={"status": "ok"}), "error", id="http-503"),
        pytest.param(httpx.ConnectError("connection refused"), "unreachable", id="connect-error"),
    ],
)
def test_app_health_with_model_response(client, monkeypatch, upstream, model_status):
    def get(*args, **kwargs):
        if isinstance(upstream, httpx.ConnectError):
            raise upstream
        return upstream

    monkeypatch.setattr(model_client.httpx, "get", get)

    response = client.get("/health")
    assert response.status_code == (200 if model_status == "ok" else 503)
    payload = response.json()
    assert payload["status"] == ("ok" if model_status == "ok" else "degraded")
    assert payload["db"] == "ok"
    assert payload["model_service"] == model_status
