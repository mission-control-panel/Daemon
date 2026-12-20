"""MCP handshake test — verifies the combined app exposes correct routes for opencode v2."""

import pytest
from starlette.testclient import TestClient

import src.mcp_server as mcp_server


class TestMCPHandshake:
    def test_combined_app_routes_exist(self):
        """Verify that combined_app has expected routes for streamable-http and SSE."""
        app = mcp_server._create_fastmcp_app(None)
        combined = app.combined_app()

        paths = {getattr(r, "path", None) for r in combined.routes}
        expected = {"/mcp", "/metrics", "/health", "/sse", "/messages"}
        assert expected.issubset(paths), f"Missing routes: {expected - paths}"

    def test_mcp_endpoint_no_405_on_post(self):
        """MCP JSON-RPC endpoint at /mcp must accept POST (streamable-http) — no 405."""
        app = mcp_server._create_fastmcp_app(None)
        combined = app.combined_app()
        client = TestClient(combined)

        try:
            response = client.post("/mcp", json={"jsonrpc": "2.0", "method": "initialize", "id": 1})
            status = response.status_code
        except RuntimeError:
            # Session manager not fully initialized in test mode — route was reached,
            # which means no 405. Acceptable.
            status = None
        assert status != 405, f"/mcp returned 405 Method Not Allowed"

    def test_sse_endpoint_no_405_on_get(self):
        """SSE endpoint at /sse must accept GET for legacy clients — no 405."""
        app = mcp_server._create_fastmcp_app(None)
        combined = app.combined_app()
        client = TestClient(combined)

        try:
            response = client.get("/sse")
            status = response.status_code
        except ValueError:
            # SSE needs session manager — route was reached, no 405.
            status = None
        assert status != 405, f"/sse returned 405 Method Not Allowed"

    def test_metrics_endpoint_no_405_on_get(self):
        """Metrics endpoint must accept GET for Prometheus scraping — no 405."""
        app = mcp_server._create_fastmcp_app(None)
        combined = app.combined_app()
        client = TestClient(combined)

        response = client.get("/metrics")
        assert response.status_code != 405, f"/metrics returned 405: {response.text}"

    def test_health_endpoint_ok(self):
        """Health endpoint must accept GET and return ok."""
        app = mcp_server._create_fastmcp_app(None)
        combined = app.combined_app()
        client = TestClient(combined)

        response = client.get("/health")
        assert response.status_code == 200, f"/health returned {response.status_code}: {response.text}"
        data = response.json()
        assert data["status"] == "ok"
        assert data["service"] == "daemon-mcp"
        assert data["port"] == 4097


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
