# System Control Tiers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Replace 9 consent keys with 2 (`allow_elevated`, `allow_dangerous`), add 15+ new system-control tools, and test every tool gate.

**Architecture:** 
A tiered consent model (`safe`, `elevated`, `dangerous`) replaces 9 consent keys with 2. Tools are classified into 3 tiers based on risk and user impact. New tools are added with their handlers and gate checks.

**Tech Stack:**
- Python 3.14, PyQt6, `src/mcp_server.py`, `src/config.py`, `src/utils/security.py`, `tests/test_mcp_*.py`
- Existing MCP tool infrastructure

**Spec:** `docs/superpowers/specs/2026-12-19-system-control-tiers-design.md`

## Global Constraints
- Strict config: no `DEFAULT_CONFIG`. New keys need `data/daemon_config.json` + `src/config.py` mapping.
- Package boundaries: `ui → autonomy → {llm, system}`.
- File writes sandboxed to `data/` via `src/utils/security.py`.
- Pre-commit: `pytest tests/ -v` green < 50s.
- No changes to `FEATURE_TOOL_MAP` or existing feature flags.

## Review Focus
- **Process management**: `list_processes`, `kill_process` (failures on invalid handles)
- **Window management**: `list_windows`, `manage_window` (min/max/close/focus) (failures on invalid handles)
- **File operations**: `write_file`, `delete_file`, `copy_file` (failures on unsandboxed paths)
- **Registry access**: `read_registry`, `write_registry` (failures on invalid keys)
- **Input control**: `mouse_scroll`, `mouse_drag`, `key_combo` (failures on invalid coordinates)

## Tasks

### Task 1: Update Config Keys

**Files:**
- Modify: `data/daemon_config.json` (lines 34-44): Replace 9 consent keys with `allow_elevated`, `allow_dangerous`
- Modify: `src/config.py` (lines 271-280): Map new keys to `CONSENT_KEYS` constant

**Interfaces:**
- Consumes: None
- Produces: None

- [ ] **Step 1: Update `data/daemon_config.json`**
```json
