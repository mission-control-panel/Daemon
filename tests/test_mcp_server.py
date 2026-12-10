"""MCP server tests migrated to FastMCP.

See tests/test_mcp_server_fastmcp.py for the current test suite.
The old http.server-based MCPHandler has been replaced with FastMCP SSE.
"""

import unittest


class TestMCPServerThreadStop(unittest.TestCase):
    def test_stop_exits_uvicorn_without_attributeerror(self):
        from src.mcp_server import MCPServerThread
        t = MCPServerThread()
        fake_uvicorn = unittest.mock.MagicMock()
        real_server = unittest.mock.MagicMock()  # stands in for FastMCP app
        t._uvicorn_server = fake_uvicorn
        t._server = real_server
        t.stop()
        self.assertTrue(fake_uvicorn.should_exit)
        real_server.shutdown.assert_not_called()
        self.assertTrue(t._stop_event)
        self.assertIsNone(t._server)


class TestObservabilityRoutes(unittest.TestCase):
    def test_metrics_and_health_routes(self):
        from starlette.testclient import TestClient
        from src.mcp_server import _create_fastmcp_app
        from src.observability import init_observability
        init_observability()

        app = _create_fastmcp_app(unittest.mock.MagicMock())
        client = TestClient(app.sse_app(), raise_server_exceptions=False)

        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertIn("metrics_initialized", health.json())

        metrics = client.get("/metrics")
        self.assertEqual(metrics.status_code, 200)
        self.assertTrue(len(metrics.text) > 0)
