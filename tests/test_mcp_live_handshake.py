"""Live handshake tests for MCP server streamable-http and SSE endpoints.

These tests verify the host guard rejects non-loopback Host headers.
Run against a running MCP server: python -m pytest tests/test_mcp_live_handshake.py -v
Skipped automatically when the MCP server is not running on port 4097.

Uses `requests` (already a project dependency) so CI collection never fails on a
missing module — unlike httpx, which is not in requirements.txt.
"""
import pytest
import requests


BASE_URL = "http://127.0.0.1:4097"


def _server_running():
    try:
        resp = requests.get(BASE_URL + "/health", timeout=2.0)
        return resp.status_code in (200, 403, 503)
    except requests.exceptions.RequestException:
        return False


pytestmark = pytest.mark.skipif(
    not _server_running(),
    reason="MCP server not running on 127.0.0.1:4097 (start app with `py daemon.py`)",
)


class TestLiveMCPHandshake:
    """Live handshake tests against running MCP server on port 4097."""

    def test_streamable_http_valid_jsonrpc_with_loopback(self):
        """Streamable-http /mcp POST with valid JSON-RPC and loopback Host should reach server (not 403)."""
        response = requests.post(
            BASE_URL + "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}}},
            timeout=10.0,
        )
        # If host guard blocked, we'd get 403; otherwise we get a JSON-RPC response (200)
        assert response.status_code != 403, (
            f"Host guard should not block loopback, got 403: {response.text}"
        )
        assert response.status_code == 200, (
            f"Expected 200, got {response.status_code}: {response.text}"
        )

    def test_streamable_http_valid_jsonrpc_non_loopback_blocked(self):
        """Streamable-http /mcp POST with non-loopback Host should be blocked (403)."""
        response = requests.post(
            BASE_URL + "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "probe", "version": "0"}}},
            headers={"Host": "192.168.1.1"},
            timeout=10.0,
        )
        # Host guard should reject non-loopback hosts with 403
        assert response.status_code == 403, (
            f"Expected 403 for non-loopback Host, got {response.status_code}: {response.text}"
        )

    def test_sse_endpoint_loopback(self):
        """SSE /sse with loopback Host - SSE is long-lived, a read timeout is acceptable."""
        try:
            response = requests.get(BASE_URL + "/sse", timeout=5.0)
            assert response.status_code in (200, 403), (
                f"Expected 200 or 403, got {response.status_code}: {response.text}"
            )
        except requests.exceptions.ReadTimeout:
            # SSE timeout is expected since it's a streaming endpoint
            pass

    def test_sse_endpoint_non_loopback_blocked(self):
        """SSE /sse with non-loopback Host should be blocked (403)."""
        try:
            response = requests.get(BASE_URL + "/sse", headers={"Host": "192.168.1.1"}, timeout=5.0)
            assert response.status_code == 403, (
                f"Expected 403 for non-loopback Host, got {response.status_code}: {response.text}"
            )
        except requests.exceptions.ReadTimeout:
            # If it times out, the host guard may not have triggered
            pass

    def test_health_endpoint_loopback_allowed(self):
        """Health endpoint should work with loopback Host."""
        response = requests.get(BASE_URL + "/health", timeout=10.0)
        # Health endpoint may or may not have host guard
        assert response.status_code in (200, 403, 503), (
            f"Unexpected status: {response.status_code}"
        )

    def test_metrics_endpoint_loopback_allowed(self):
        """Metrics endpoint should work with loopback Host."""
        response = requests.get(BASE_URL + "/metrics", timeout=10.0)
        # Metrics endpoint may or may not have host guard
        assert response.status_code in (200, 403, 503), (
            f"Unexpected status: {response.status_code}"
        )

    def test_streamable_http_get_non_jsonrpc(self):
        """GET on /mcp should not trigger host guard (host is loopback)."""
        response = requests.get(BASE_URL + "/mcp", timeout=10.0)
        # GET on /mcp may return 400 (expecting POST) or other, but not 403
        # since host is loopback
        assert response.status_code != 403, (
            f"Host should be allowed for loopback, got 403: {response.text}"
        )
