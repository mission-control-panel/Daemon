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


class TestFeatureGates(unittest.TestCase):
    def test_feature_toggle_blocks_gated_tools(self):
        from src.mcp_server import _is_tool_allowed
        srv = unittest.mock.MagicMock()
        srv._config = {}
        srv._features = {"memory_sync": False, "code_intelligence": False, "desktop_interaction": False}
        for tool, feat in [
            ("query_semantic_memory", "memory_sync"),
            ("lsp_get_diagnostics", "code_intelligence"),
            ("uia_get_window_tree", "desktop_interaction"),
        ]:
            allowed, err = _is_tool_allowed(srv, tool)
            self.assertFalse(allowed, tool)
            self.assertIn(feat, err)

    def test_handlers_enforce_feature_gate(self):
        """Handler-level: blocked features must not reach the underlying client/tools."""
        from src.mcp_server import _handle_lsp_get_diagnostics, _handle_uia_get_window_tree
        srv = unittest.mock.MagicMock()
        srv._config = {}
        srv._features = {"code_intelligence": False, "desktop_interaction": False}
        srv._lsp_client = unittest.mock.MagicMock()

        result = _handle_lsp_get_diagnostics(srv, "x.py")
        self.assertIn("code_intelligence", result["content"][0]["text"])
        srv._lsp_client.get_diagnostics.assert_not_called()

        with unittest.mock.patch("src.system.uia_navigator.UIANavigator") as nav:
            result = _handle_uia_get_window_tree(srv, None, 3)
        self.assertIn("desktop_interaction", result["content"][0]["text"])
        nav.assert_not_called()


class TestActivityMetricsTool(unittest.TestCase):
    def test_tool_registered(self):
        import asyncio
        from src.mcp_server import _create_fastmcp_app
        app = _create_fastmcp_app(unittest.mock.MagicMock())
        names = [t.name for t in asyncio.run(app.list_tools())]
        self.assertIn("get_activity_metrics", names)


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
