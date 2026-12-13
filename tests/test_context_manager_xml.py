"""Tests for _xml_escape in src.llm.context_manager."""


def test_xml_escape_ampersand():
    from src.llm.context_manager import _xml_escape
    assert _xml_escape("A&B") == "A&amp;B"


def test_xml_escape_angle_brackets():
    from src.llm.context_manager import _xml_escape
    assert _xml_escape("<test>") == "&lt;test&gt;"


def test_xml_escape_no_change():
    from src.llm.context_manager import _xml_escape
    assert _xml_escape("plain text 123") == "plain text 123"
