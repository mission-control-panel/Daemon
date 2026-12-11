"""Drift gate: committed generated agent tables must match live code.

Runs the generator's render() in-process and compares to
docs/generated/agent-tables.md. Regenerate with:
  py scripts/generate_agent_docs.py
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "generate_agent_docs", ROOT / "scripts" / "generate_agent_docs.py"
)
gen = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen)


def test_generated_agent_tables_not_stale():
    committed = (ROOT / "docs" / "generated" / "agent-tables.md").read_text(encoding="utf-8")
    assert committed == gen.render(), (
        "docs/generated/agent-tables.md is stale — "
        "run `py scripts/generate_agent_docs.py` and commit the result"
    )


def test_generated_tool_count_matches_mcp_source():
    src = (ROOT / "src" / "mcp_server.py").read_text(encoding="utf-8")
    assert len(gen.collect_tools()) == src.count("@app.tool()")
    assert len(gen.collect_tools()) > 0
