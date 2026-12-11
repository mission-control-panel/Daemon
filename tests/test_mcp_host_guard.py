from types import SimpleNamespace

from starlette.testclient import TestClient

from src.mcp_server import _create_fastmcp_app


def _client(host="127.0.0.1:4097"):
    app = _create_fastmcp_app(SimpleNamespace(_activity_provider=None))
    return TestClient(app.sse_app(), base_url=f"http://{host}", raise_server_exceptions=False)


def test_loopback_host_allowed():
    resp = _client().get("/health")
    assert resp.status_code == 200


def test_foreign_host_rejected():
    resp = _client().get("/health", headers={"Host": "evil.example"})
    assert resp.status_code == 403


def test_foreign_host_on_metrics_rejected():
    resp = _client().get("/metrics", headers={"Host": "evil.example:4097"})
    assert resp.status_code == 403
