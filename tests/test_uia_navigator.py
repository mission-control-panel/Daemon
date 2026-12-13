from types import SimpleNamespace

import pytest

from src.system.uia_navigator import UIANavigator


class FakePattern:
    def __init__(self, read_only=False):
        self.CurrentIsReadOnly = read_only
        self.calls = []

    def Invoke(self):
        self.calls.append(("invoke",))

    def SetValue(self, text):
        self.calls.append(("set_value", text))

    def Expand(self):
        self.calls.append(("expand",))

    def Collapse(self):
        self.calls.append(("collapse",))

    def Scroll(self, horizontal, vertical):
        self.calls.append(("scroll", horizontal, vertical))

    def Select(self):
        self.calls.append(("select",))


class FakeElement:
    def __init__(
        self,
        name,
        control_type,
        *,
        automation_id="",
        class_name="",
        children=None,
        patterns=None,
    ):
        self.CurrentName = name
        self.CurrentControlType = control_type
        self.CurrentAutomationId = automation_id
        self.CurrentClassName = class_name
        self.CurrentBoundingRectangle = SimpleNamespace(
            left=10, top=20, right=110, bottom=60
        )
        self.CurrentIsOffscreen = False
        self.children = children or []
        self.patterns = patterns or {}
        self.parent = None
        for child in self.children:
            child.parent = self

    def GetCurrentPattern(self, pattern_id):
        if pattern_id not in self.patterns:
            raise OSError("pattern unavailable")
        return self.patterns[pattern_id]


class FakeWalker:
    @staticmethod
    def GetFirstChildElement(element):
        return element.children[0] if element.children else None

    @staticmethod
    def GetNextSiblingElement(element):
        if element.parent is None:
            return None
        siblings = element.parent.children
        index = siblings.index(element) + 1
        return siblings[index] if index < len(siblings) else None


class FakeAutomation:
    def __init__(self, root):
        self.root = root

    def ElementFromHandle(self, handle):
        return self.root

    @staticmethod
    def CreateTrueCondition():
        return object()

    @staticmethod
    def CreateTreeWalker(condition):
        return FakeWalker()


@pytest.fixture
def ui():
    invoke = FakePattern()
    value = FakePattern()
    expand = FakePattern()
    scroll = FakePattern()
    select = FakePattern()
    save = FakeElement(
        "Save",
        50000,
        automation_id="saveButton",
        class_name="Button",
        patterns={10000: invoke},
    )
    editor = FakeElement(
        "Editor",
        50004,
        automation_id="document",
        patterns={10002: value},
    )
    menu = FakeElement(
        "File",
        50011,
        automation_id="fileMenu",
        children=[save],
        patterns={10005: expand, 10004: scroll, 10010: select},
    )
    root = FakeElement("Notepad", 50032, children=[menu, editor])
    navigator = UIANavigator(
        automation_provider=lambda: FakeAutomation(root),
        foreground_window_provider=lambda: 42,
        window_title_provider=lambda handle: "Untitled - Notepad",
    )
    return navigator, {
        "invoke": invoke,
        "value": value,
        "expand": expand,
        "scroll": scroll,
        "select": select,
    }


def test_dump_tree_serializes_semantics_and_patterns(ui):
    navigator, _ = ui

    result = navigator.dump_tree()

    assert result["window_handle"] == 42
    assert result["window_title"] == "Untitled - Notepad"
    assert result["error"] is None
    assert result["truncated"] is False
    root = result["tree"][0]
    save = root["children"][0]["children"][0]
    assert save["automation_id"] == "saveButton"
    assert save["control_type"] == "Button"
    assert save["bounding_rect"] == {
        "left": 10,
        "top": 20,
        "right": 110,
        "bottom": 60,
    }
    assert save["patterns"] == ["Invoke"]


def test_dump_tree_marks_depth_truncation(ui):
    navigator, _ = ui

    result = navigator.dump_tree(max_depth=1)

    assert result["truncated"] is True
    assert result["tree"][0]["children"][0]["children"] == []


def test_find_element_supports_fields_and_semantic_path(ui):
    navigator, _ = ui

    by_fields = navigator.find_element(
        42, {"automation_id": "saveButton", "control_type": "button"}
    )
    by_path = navigator.find_element(42, {"xpath": "/Notepad/File/Save"})

    assert by_fields["name"] == "Save"
    assert by_path["automation_id"] == "saveButton"
    assert navigator.find_element(42, {"name": "Missing"}) is None


@pytest.mark.parametrize(
    ("query", "action", "text", "pattern_name", "expected_call"),
    [
        ({"name": "Save"}, "click", None, "invoke", ("invoke",)),
        ({"automation_id": "document"}, "type", "hello", "value", ("set_value", "hello")),
        ({"name": "File"}, "expand", None, "expand", ("expand",)),
        ({"name": "File"}, "collapse", None, "expand", ("collapse",)),
        ({"name": "File"}, "scroll", None, "scroll", ("scroll", 2, 4)),
        ({"name": "File"}, "select", None, "select", ("select",)),
    ],
)
def test_invoke_element_uses_expected_pattern(
    ui, query, action, text, pattern_name, expected_call
):
    navigator, patterns = ui

    result = navigator.invoke_element(42, query, action, text)

    assert result == {"success": True, "result": f"{action} completed", "error": None}
    assert patterns[pattern_name].calls[-1] == expected_call


def test_invoke_element_reports_invalid_requests(ui):
    navigator, _ = ui

    assert navigator.invoke_element(42, {"name": "Editor"}, "type")["error"] == (
        "Text is required for the 'type' action"
    )
    assert navigator.invoke_element(42, {"name": "Missing"}, "click")["error"] == (
        "No UIA element matched the query"
    )
    assert navigator.invoke_element(42, {"name": "Save"}, "delete")["error"] == (
        "Unsupported UIA action: delete"
    )


class _IndexedWalker:
    """O(1) sibling walker (FakeWalker's list.index is O(n) per hop)."""

    @staticmethod
    def GetFirstChildElement(element):
        return element.children[0] if element.children else None

    @staticmethod
    def GetNextSiblingElement(element):
        if element.parent is None:
            return None
        siblings = element.parent.children
        nxt = element._sibling_index + 1
        return siblings[nxt] if nxt < len(siblings) else None


class _IndexedAutomation(FakeAutomation):
    @staticmethod
    def CreateTreeWalker(condition):
        return _IndexedWalker()


def _indexed(element):
    element._sibling_index = 0
    stack = [element]
    while stack:
        node = stack.pop()
        for i, child in enumerate(node.children):
            child._sibling_index = i
            stack.append(child)
    return element


def _count_nodes(node):
    return 1 + sum(_count_nodes(c) for c in node["children"])


def _deep_chain(depth):
    node = FakeElement(f"leaf-{depth}", 50020)
    _indexed(node)
    for i in range(depth - 1, -1, -1):
        node = FakeElement(f"node-{i}", 50020, children=[node])
        _indexed(node)
    return node


def _make_nav(root, **kwargs):
    return UIANavigator(
        automation_provider=lambda: _IndexedAutomation(root),
        foreground_window_provider=lambda: 42,
        window_title_provider=lambda handle: "",
        **kwargs,
    )


def test_dump_tree_deep_chain_capped_at_walk_depth():
    root = _deep_chain(2000)
    result = _make_nav(root).dump_tree(max_depth=2000)
    assert result["truncated"] is True
    assert _count_nodes(result["tree"][0]) == 13  # depths 0..12


def test_dump_tree_wide_tree_respects_node_budget():
    children = [FakeElement(f"c{i}", 50020) for i in range(6000)]
    root = _indexed(FakeElement("root", 50032, children=children))
    result = _make_nav(root).dump_tree(max_depth=1)
    assert result["truncated"] is True
    assert _count_nodes(result["tree"][0]) == 5000


def test_find_element_deep_chain_terminates_at_depth_cap():
    root = _deep_chain(2000)
    nav = _make_nav(root)
    assert nav.find_element(42, {"name": "leaf-2000"}) is None
    assert nav.find_element(42, {"name": "node-5"})["name"] == "node-5"


def test_find_element_does_not_query_patterns_for_unmatched_nodes():
    calls = []

    class CountingElement(FakeElement):
        def GetCurrentPattern(self, pattern_id):
            calls.append(pattern_id)
            return super().GetCurrentPattern(pattern_id)

    leaf = CountingElement("leaf", 50020)
    root = _indexed(CountingElement("root", 50032, children=[leaf]))
    nav = _make_nav(root)
    assert nav.find_element(42, {"name": "missing"}) is None
    assert calls == []


class _CountingWalker:
    """Indexed walker counting sibling-enumeration COM calls."""

    def __init__(self):
        self.next_sibling_calls = 0
        self.first_child_calls = 0

    def GetFirstChildElement(self, element):
        self.first_child_calls += 1
        return element.children[0] if element.children else None

    def GetNextSiblingElement(self, element):
        self.next_sibling_calls += 1
        if element.parent is None:
            return None
        siblings = element.parent.children
        nxt = element._sibling_index + 1
        return siblings[nxt] if nxt < len(siblings) else None


class _CountingAutomation(FakeAutomation):
    def __init__(self, root):
        super().__init__(root)
        self.walker = _CountingWalker()

    def CreateTreeWalker(self, condition):
        return self.walker


def _wide_nav(n_children):
    children = [FakeElement(f"c{i}", 50020) for i in range(n_children)]
    root = _indexed(FakeElement("root", 50032, children=children))
    automation = _CountingAutomation(root)
    nav = UIANavigator(
        automation_provider=lambda: automation,
        foreground_window_provider=lambda: 42,
        window_title_provider=lambda handle: "",
    )
    return nav, automation.walker


def test_find_element_wide_tree_sibling_enumeration_bounded_by_budget():
    nav, walker = _wide_nav(20000)
    assert nav.find_element(42, {"name": "missing"}) is None
    # Budget is 5000 visited nodes; sibling enumeration must stop there
    # instead of walking all 20000 children up front.
    assert walker.next_sibling_calls <= nav._max_nodes


def test_find_element_wide_tree_early_match_skips_remaining_siblings():
    nav, walker = _wide_nav(20000)
    found = nav.find_element(42, {"name": "c3"})
    assert found["name"] == "c3"
    assert walker.next_sibling_calls <= nav._max_nodes
    assert walker.next_sibling_calls < 20000


def test_unavailable_uia_returns_explicit_error():
    navigator = UIANavigator(
        automation_provider=lambda: None,
        foreground_window_provider=lambda: 42,
        window_title_provider=lambda handle: "",
    )

    result = navigator.dump_tree()

    assert result["tree"] == []
    assert result["error"] == "Windows UI Automation is unavailable"
