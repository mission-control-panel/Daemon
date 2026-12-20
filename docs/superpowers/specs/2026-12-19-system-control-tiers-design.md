# System Control Tiers — Design Doc

## Intent
Collapse 9 consent keys → 2 (`allow_elevated`, `allow_dangerous`), add 15+ new system-control tools, test every tool gate.

## Goals
- Tier model: `safe` (no gate), `elevated` (1 consent), `dangerous` (1 consent)
- Add process, window, audio, power, file, input, registry tools
- All existing + new tools classified into 3 tiers
- Full gate test coverage

## Non-Goals
- Rewrite `_is_tool_allowed` logic (reuse, just simplify keys)
- Change feature flags (keep `FEATURE_TOOL_MAP` as-is)
- Add UI for consent (out of scope)

## Approaches Considered
| | A. Tier (2 consent keys) | B. Single toggle | C. Feature-only |
|---|---|---|---|
| Granularity | 3 tiers | 2 tiers | Feature-based only |
| Config churn | Medium (migrate 9→2) | Low (1 key) | Low (drop consent) |
| UX clarity | ✅ Clear tiers | ⚠️ All-or-nothing | ⚠️ Less user control |
| **Pick** | **A** (approved) | — | — |

## Constraints
- **Strict config**: no `DEFAULT_CONFIG`. New keys need `data/daemon_config.json` + `src/config.py` mapping (KeyError on boot if missing).
- Package boundaries: `ui → autonomy → {llm, system}`.
- File writes sandboxed to `data/` via `src/utils/security.py`.
- Pre-commit: `pytest tests/ -v` green < 50s.

## Tool Tier Classification

### Safe (no gate)
`list_directory`, `read_file`, `search_codebase`, `get_memory`, `get_diary`, `query_memory`, `query_semantic_memory`, `get_activity_metrics`, `get_screen_time`, `get_recent_git_diff`, `get_reminders`, `dismiss_reminder`, `uia_get_window_tree`, `get_browser_context`, `get_screen_context`
**New safe**: `list_processes`, `list_windows`, `read_registry`

### Elevated (consent: `allow_elevated`)
`change_visual_state`, `trigger_pet_animation`, `send_system_toast`, `set_reminder`, `set_log_level`, `move_mouse`, `vision_click_coordinate`, `browser_navigation`, `uia_interact_element`, `execute_os_action`
**New elevated**: `set_volume`, `mute_audio`, `mouse_scroll`, `mouse_drag`, `write_file`, `copy_file`

### Dangerous (consent: `allow_dangerous`)
`read_clipboard`, `capture_blackmail_evidence`, `vision_capture_screen`, `simulate_keystroke`
**New dangerous**: `kill_process`, `manage_window` (min/max/close/focus), `power_action` (sleep/shutdown/restart/logoff), `delete_file`, `write_registry`, `key_combo`

## Files to Touch
| File | Change |
|------|--------|
| `data/daemon_config.json` | Replace 9 consent keys with `allow_elevated`, `allow_dangerous` |
| `src/config.py` | Map 2 new keys to `CONSENT_KEYS` constant; remove old 9 |
| `src/mcp_server.py` | Update `CONSENT_TOOL_MAP` to 2 keys; add 15+ `@app.tool()` + handlers |
| `src/utils/security.py` | Extend safe-write sandbox for new file ops |
| `tests/test_mcp_*.py` | Full gate tests for all 44+ tools |

## Migration
- Old 9 keys in config file will be ignored (not mapped → not read)
- New keys default to `false` (fail-closed)

## Test Strategy
- One test per tool: verify gate allows when consent granted, denies when not
- Parametrized matrix: tool × (safe/elevated/dangerous) × (allowed/denied)
- Cover new + existing tools

## Approval
**Awaiting human approval of this design before writing plan.**