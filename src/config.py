# src/config.py
# Fixed version with proper function nesting

from __future__ import annotations
import itertools
import json
import logging
import copy
import os
import shutil
import sys
import threading
from pathlib import Path
from dotenv import load_dotenv

# Try to load .env from project root
load_dotenv()

logger = logging.getLogger(__name__)

class MissingConfigurationError(Exception):
    """Raised when critical configuration values or files are missing."""
    pass


# Secrets never come from JSON config. Environment variables are the portable
# source; Windows Credential Manager is an optional local fallback.
_SECRET_ENV_MAP = {
    ("llm", "api_key"): ("OPENCODE_API_KEY", "Daemon/OpenCodeApiKey"),
    ("llm", "server_password"): ("OPENCODE_SERVER_PASSWORD", "Daemon/OpenCodeServerPassword"),
    ("llm", "zen_api_key"): ("OPENCODE_ZEN_API_KEY", "Daemon/OpenCodeZenApiKey"),
    ("ide_bridge", "token"): ("IDE_BRIDGE_TOKEN", "Daemon/IdeBridgeToken"),
}


def _credential_manager_value(target: str) -> str:
    """Read a generic Windows Credential Manager value without exposing it."""
    if os.name != "nt":
        return ""
    try:
        import win32cred

        credential = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)
        value = credential.get("CredentialBlob", b"")
        if isinstance(value, bytes):
            if b"\x00" in value:
                value = value.decode("utf-16-le")
            else:
                value = value.decode("utf-8")
        return value.strip() if isinstance(value, str) else ""
    except (ImportError, OSError, UnicodeError):
        return ""
    except Exception:
        # pywin32 raises pywintypes.error when target is not registered.
        return ""


def _store_credential(target: str, value: str) -> None:
    """Persist a secret in the current user's Windows Credential Manager."""
    if not value:
        return
    if os.name != "nt":
        raise MissingConfigurationError(
            "Windows Credential Manager is required to persist provider credentials."
        )
    try:
        import win32cred

        win32cred.CredWrite(
            {
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": target,
                "UserName": "Daemon",
                "CredentialBlob": value,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            },
            0,
        )
    except ImportError as exc:
        raise MissingConfigurationError(
            "pywin32 is required to save credentials to Windows Credential Manager."
        ) from exc
    except Exception as exc:
        logger.error("Credential Manager write failed for %s: %s", target, type(exc).__name__)
        raise MissingConfigurationError(
            "Could not save credential to Windows Credential Manager."
        ) from exc


def _delete_credential(target: str) -> None:
    """Remove a stored credential (user cleared it in Settings)."""
    if os.name != "nt":
        return
    try:
        import win32cred

        win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
    except Exception:
        pass  # missing credential or pywin32 quirk: nothing to delete


def _secret_value(env_name: str, target: str) -> str:
    value = os.environ.get(env_name, "")
    return value.strip() if value and value.strip() else _credential_manager_value(target)

if getattr(sys, "frozen", False):
    _local_app_data = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    STORAGE_DIR = Path(_local_app_data) / "Daemon"
else:
    STORAGE_DIR = Path(__file__).parent.parent / "data"
CONFIG_PATH = STORAGE_DIR / "daemon_config.json"

FLAT_TO_NESTED = {
    "USER_UID": ("user", "uid"),
    "USER_DISPLAY_NAME": ("user", "display_name"),
    "LLM_PROVIDER": ("llm", "engine"),
    "OLLAMA_URL": ("llm", "ollama_url"),
    "OLLAMA_MODEL": ("llm", "ollama_model"),
    "MODELFILE_PATH": ("llm", "modelfile_path"),
    "OPENCODE_API_MODEL_ID": ("llm", "model_id"),
    "OPENCODE_API_MODEL_PROVIDER": ("llm", "provider"),
    "OPENCODE_API_TIMEOUT_SEC": ("llm", "timeout_sec"),
    "OPENCODE_API_KEY": ("llm", "api_key"),
    "OPENCODE_ZEN_API_KEY": ("llm", "zen_api_key"),
    "OPENCODE_SERVER_URL": ("llm", "server_url"),
    "pet_scale": ("pet", "scale"),
    "pet_opacity": ("pet", "opacity"),
    "pet_speed_multiplier": ("pet", "speed_multiplier"),
    "pet_speed": ("pet", "speed_multiplier"),
    "chattiness": ("pet", "chattiness"),
    "pet_id": ("pet", "id"),
    "PET_ACTIVE_PERSONAS": ("pet", "active_personas"),
    "tts_enabled": ("tts", "enabled"),
    "tts_rate": ("tts", "rate"),
    "tts_volume": ("tts", "volume"),
    "tts_voice_id": ("tts", "voice_id"),
    "tts_pitch": ("tts", "pitch"),
    "allow_intrusive_animations": ("consent", "allow_intrusive_animations"),
    "allow_audio_disruptions": ("consent", "allow_audio_disruptions"),
    "allow_browser_redirection": ("consent", "allow_browser_redirection"),
    "allow_clipboard_hijacking": ("consent", "allow_clipboard_hijacking"),
    "allow_mouse_interference": ("consent", "allow_mouse_interference"),
    "allow_keyboard_injection": ("consent", "allow_keyboard_injection"),
    "allow_window_management": ("consent", "allow_window_management"),
    "allow_log_level_change": ("consent", "allow_log_level_change"),
    "allow_memory_read": ("consent", "allow_memory_read"),
    "IDE_BRIDGE_HOST": ("ide_bridge", "host"),
    "IDE_BRIDGE_PORT": ("ide_bridge", "port"),
    "IDE_BRIDGE_TOKEN": ("ide_bridge", "token"),
    "feature_pet_interaction": ("features", "pet_interaction"),
    "feature_memory_sync": ("features", "memory_sync"),
    "feature_code_intelligence": ("features", "code_intelligence"),
    "feature_desktop_interaction": ("features", "desktop_interaction"),
    "window_monitor": ("window", "monitor"),
    "MCP_HOST": ("mcp", "host"),
    "MCP_PORT": ("mcp", "port"),
    "APM_HYPER_THRESHOLD": ("behavior", "apm_hyper_threshold"),
    "APM_WINDOW_SECONDS": ("behavior", "apm_window_seconds"),
    "SPEECH_BUBBLE_DURATION_MS": ("behavior", "speech_bubble_duration_ms"),
    "OPENCODE_TIMEOUT_SECONDS": ("behavior", "opencode_timeout_seconds"),
    "WANDER_SPEED_PX": ("behavior", "wander_speed_px"),
    "HYPER_SPEED_MULTIPLIER": ("behavior", "hyper_speed_multiplier"),
    "GRAVITY_ACCELERATION": ("behavior", "gravity_acceleration"),
    "THROW_VELOCITY_THRESHOLD": ("behavior", "throw_velocity_threshold"),
    "THROW_FRICTION": ("behavior", "throw_friction"),
    "GROUND_PADDING_PX": ("behavior", "ground_padding_px"),
    "CHASE_ENTER_RADIUS_PX": ("behavior", "chase_enter_radius_px"),
    "CHASE_EXIT_RADIUS_PX": ("behavior", "chase_exit_radius_px"),
    "SLEEP_IDLE_SECONDS": ("behavior", "sleep_idle_seconds"),
    "BOREDOM_TIMEOUT_SEC": ("behavior", "boredom_timeout_sec"),
    "AUTONOMOUS_QUERY_INTERVAL_SEC": ("behavior", "autonomous_query_interval_sec"),
    "ACTIVE_CHAT_INTERVAL_SEC": ("behavior", "active_chat_interval_sec"),
    "JOKE_INTERVAL_SEC": ("behavior", "joke_interval_sec"),
    "AUTONOMOUS_COOLDOWN_SEC": ("behavior", "autonomous_cooldown_sec"),
    "BEHAVIOR_TICK_MS": ("behavior", "behavior_tick_ms"),
    "WRITE_COALESCE_FLUSH_SEC": ("behavior", "write_coalesce_flush_sec"),
    "SILENCE_THRESHOLD": ("behavior", "silence_threshold"),
    "ENGAGED_THRESHOLD": ("behavior", "engaged_threshold"),
    "BASE_INTERVAL_SEC": ("behavior", "base_interval_sec"),
    "MAX_BACKOFF_SEC": ("behavior", "max_backoff_sec"),
    "BACKOFF_MULTIPLIER": ("behavior", "backoff_multiplier"),
    "EMOTION_TICK_SEC": ("behavior", "emotion_tick_sec"),
    "RAPID_WINDOW_SWITCH_THRESHOLD": ("behavior", "rapid_window_switch_threshold"),
    "FSM_TICK_MS": ("behavior", "fsm_tick_ms"),
    "CLICK_THROUGH_POLL_MS": ("behavior", "click_through_poll_ms"),
    "THOUGHT_POOL_SIZE": ("behavior", "thought_pool_size"),
    "THOUGHT_POOL_THRESHOLD": ("behavior", "thought_pool_threshold"),
    "THOUGHT_POOL_REFILL_COUNT": ("behavior", "thought_pool_refill_count"),
    "POOL_DECAY_INTERVAL_SEC": ("behavior", "pool_decay_interval_sec"),
    "POOL_REFILL_PERIODIC_SEC": ("behavior", "pool_refill_periodic_sec"),
    "APM_PANIC_THRESHOLD_LOW": ("behavior", "apm_panic_threshold_low"),
    "APM_PANIC_THRESHOLD_HIGH": ("behavior", "apm_panic_threshold_high"),
    "APM_PANIC_COOLDOWN_SEC": ("behavior", "apm_panic_cooldown_sec"),
    "APM_STATE_CHANGE_COOLDOWN": ("behavior", "apm_state_change_cooldown"),
    "LOG_LEVEL": ("logging", "level"),
    "LOG_DIR": ("logging", "dir"),
    "LOG_RETENTION_DAYS": ("logging", "retention_days"),
    "BRAIN_PATH": ("storage", "brain_path"),
    "STATE_PATH": ("storage", "state_path"),
    "RESPONSE_CACHE_PATH": ("storage", "response_cache_path"),
    "THOUGHTS_LOG_PATH": ("storage", "thoughts_log_path"),
    "PET_WIDTH": ("visuals", "pet_width"),
    "PET_HEIGHT": ("visuals", "pet_height"),
    "PET_CORNER_RADIUS": ("visuals", "pet_corner_radius"),
    "BODY_BLUE": ("visuals", "body_blue"),
    "BODY_DARK": ("visuals", "body_dark"),
    "EYE_WHITE": ("visuals", "eye_white"),
    "EYE_PUPIL": ("visuals", "eye_pupil"),
    "ACCENT_YELLOW": ("visuals", "accent_yellow"),
    "ACCENT_RED": ("visuals", "accent_red"),
    "BUBBLE_BG": ("visuals", "bubble_bg"),
    "BUBBLE_BORDER": ("visuals", "bubble_border"),
    "HYPER_FLASH": ("visuals", "hyper_flash"),
    "BUBBLE_TEXT_COLOR": ("visuals", "bubble_text_color"),
    "BUBBLE_MAX_CHARS": ("visuals", "bubble_max_chars"),
    "BUBBLE_MAX_WIDTH": ("visuals", "bubble_max_width"),
    "BUBBLE_PADDING": ("visuals", "bubble_padding"),
    "BUBBLE_CORNER_RADIUS": ("visuals", "bubble_corner_radius"),
    "BUBBLE_FONT_SIZE": ("visuals", "bubble_font_size"),
    "INPUT_WIDTH": ("visuals", "input_width"),
    "INPUT_HEIGHT": ("visuals", "input_height"),
    "INPUT_Y_OFFSET": ("visuals", "input_y_offset"),
    "_PERSONA_HINT": ("triggers", "persona_hint"),
    "RISKY_KEYWORDS": ("triggers", "risky_keywords"),
    "TASK_MANAGER_KEYWORDS": ("triggers", "task_manager_keywords"),
    "PROCRASTINATION_DOMAINS": ("triggers", "procrastination_domains"),
    "BUBBLE_QUEUE_MAX_SIZE": ("behavior", "bubble_queue_max_size"),
    "SHORT_BUBBLE_DURATION_MS": ("behavior", "short_bubble_duration_ms"),
    "SHORT_BUBBLE_CHAR_LIMIT": ("behavior", "short_bubble_char_limit"),
    "BUBBLE_MS_PER_CHAR": ("behavior", "bubble_ms_per_char"),
    "BUBBLE_MIN_DURATION_MS": ("behavior", "bubble_min_duration_ms"),
    "BUBBLE_MAX_DURATION_MS": ("behavior", "bubble_max_duration_ms"),
    "DIALOGUE_MAX_LENGTH": ("behavior", "dialogue_max_length"),
    "TYPEWRITER_TICK_MS": ("visuals", "typewriter_tick_ms"),
    "TYPEWRITER_CHARS_PER_TICK": ("visuals", "typewriter_chars_per_tick"),
    "SQUASH_STRETCH_DURATION_MS": ("behavior", "squash_stretch_duration_ms"),
    "MIN_CHASE_DURATION_MS": ("behavior", "min_chase_duration_ms"),
    "PERIMETER_FALL_CHANCE": ("behavior", "perimeter_fall_chance"),
    "PARTICLE_MAX_COUNT": ("behavior", "particle_max_count"),
    "SHAKE_DURATION_MS": ("behavior", "shake_duration_ms"),
    "BOUNCE_DURATION_MS": ("behavior", "bounce_duration_ms"),
    "SPIN_DURATION_MS": ("behavior", "spin_duration_ms"),
    "LOOK_AWAY_DURATION_MS": ("behavior", "look_away_duration_ms"),
}

NESTED_TO_FLAT = {
    ("user", "uid"): "USER_UID",
    ("user", "display_name"): "USER_DISPLAY_NAME",
    ("llm", "model_id"): "OPENCODE_API_MODEL_ID",
    ("llm", "engine"): "LLM_PROVIDER",
    ("llm", "ollama_url"): "OLLAMA_URL",
    ("llm", "ollama_model"): "OLLAMA_MODEL",
    ("llm", "modelfile_path"): "MODELFILE_PATH",
    ("llm", "provider"): "OPENCODE_API_MODEL_PROVIDER",
    ("llm", "server_url"): "OPENCODE_SERVER_URL",
    ("llm", "timeout_sec"): "OPENCODE_API_TIMEOUT_SEC",
    ("llm", "api_key"): "OPENCODE_API_KEY",
    ("llm", "zen_api_key"): "OPENCODE_ZEN_API_KEY",
    ("pet", "scale"): "pet_scale",
    ("pet", "opacity"): "pet_opacity",
    ("pet", "speed_multiplier"): "pet_speed_multiplier",
    ("pet", "speed_multiplier"): "pet_speed_multiplier",
    ("pet", "chattiness"): "chattiness",
    ("pet", "id"): "pet_id",
    ("pet", "active_personas"): "PET_ACTIVE_PERSONAS",
    ("tts", "enabled"): "tts_enabled",
    ("tts", "rate"): "tts_rate",
    ("tts", "volume"): "tts_volume",
    ("tts", "voice_id"): "tts_voice_id",
    ("tts", "pitch"): "tts_pitch",
    ("consent", "allow_intrusive_animations"): "allow_intrusive_animations",
    ("consent", "allow_audio_disruptions"): "allow_audio_disruptions",
    ("consent", "allow_browser_redirection"): "allow_browser_redirection",
    ("consent", "allow_clipboard_hijacking"): "allow_clipboard_hijacking",
    ("consent", "allow_mouse_interference"): "allow_mouse_interference",
    ("consent", "allow_keyboard_injection"): "allow_keyboard_injection",
    ("consent", "allow_window_management"): "allow_window_management",
    ("consent", "allow_log_level_change"): "allow_log_level_change",
    ("consent", "allow_memory_read"): "allow_memory_read",
    ("window", "monitor"): "window_monitor",
    ("features", "pet_interaction"): "feature_pet_interaction",
    ("features", "memory_sync"): "feature_memory_sync",
    ("features", "code_intelligence"): "feature_code_intelligence",
    ("features", "desktop_interaction"): "feature_desktop_interaction",
    ("mcp", "host"): "MCP_HOST",
    ("mcp", "port"): "MCP_PORT",
    ("behavior", "apm_hyper_threshold"): "APM_HYPER_THRESHOLD",
    ("behavior", "apm_window_seconds"): "APM_WINDOW_SECONDS",
    ("behavior", "speech_bubble_duration_ms"): "SPEECH_BUBBLE_DURATION_MS",
    ("behavior", "opencode_timeout_seconds"): "OPENCODE_TIMEOUT_SECONDS",
    ("behavior", "wander_speed_px"): "WANDER_SPEED_PX",
    ("behavior", "hyper_speed_multiplier"): "HYPER_SPEED_MULTIPLIER",
    ("behavior", "gravity_acceleration"): "GRAVITY_ACCELERATION",
    ("behavior", "throw_velocity_threshold"): "THROW_VELOCITY_THRESHOLD",
    ("behavior", "throw_friction"): "THROW_FRICTION",
    ("behavior", "ground_padding_px"): "GROUND_PADDING_PX",
    ("behavior", "chase_enter_radius_px"): "CHASE_ENTER_RADIUS_PX",
    ("behavior", "chase_exit_radius_px"): "CHASE_EXIT_RADIUS_PX",
    ("behavior", "sleep_idle_seconds"): "SLEEP_IDLE_SECONDS",
    ("behavior", "boredom_timeout_sec"): "BOREDOM_TIMEOUT_SEC",
    ("behavior", "autonomous_query_interval_sec"): "AUTONOMOUS_QUERY_INTERVAL_SEC",
    ("behavior", "active_chat_interval_sec"): "ACTIVE_CHAT_INTERVAL_SEC",
    ("behavior", "joke_interval_sec"): "JOKE_INTERVAL_SEC",
    ("behavior", "autonomous_cooldown_sec"): "AUTONOMOUS_COOLDOWN_SEC",
    ("behavior", "behavior_tick_ms"): "BEHAVIOR_TICK_MS",
    ("behavior", "write_coalesce_flush_sec"): "WRITE_COALESCE_FLUSH_SEC",
    ("behavior", "silence_threshold"): "SILENCE_THRESHOLD",
    ("behavior", "engaged_threshold"): "ENGAGED_THRESHOLD",
    ("behavior", "base_interval_sec"): "BASE_INTERVAL_SEC",
    ("behavior", "max_backoff_sec"): "MAX_BACKOFF_SEC",
    ("behavior", "backoff_multiplier"): "BACKOFF_MULTIPLIER",
    ("behavior", "emotion_tick_sec"): "EMOTION_TICK_SEC",
    ("behavior", "rapid_window_switch_threshold"): "RAPID_WINDOW_SWITCH_THRESHOLD",
    ("behavior", "fsm_tick_ms"): "FSM_TICK_MS",
    ("behavior", "click_through_poll_ms"): "CLICK_THROUGH_POLL_MS",
    ("behavior", "thought_pool_size"): "THOUGHT_POOL_SIZE",
    ("behavior", "thought_pool_threshold"): "THOUGHT_POOL_THRESHOLD",
    ("behavior", "thought_pool_refill_count"): "THOUGHT_POOL_REFILL_COUNT",
    ("behavior", "pool_decay_interval_sec"): "POOL_DECAY_INTERVAL_SEC",
    ("behavior", "pool_refill_periodic_sec"): "POOL_REFILL_PERIODIC_SEC",
    ("behavior", "apm_panic_threshold_low"): "APM_PANIC_THRESHOLD_LOW",
    ("behavior", "apm_panic_threshold_high"): "APM_PANIC_THRESHOLD_HIGH",
    ("behavior", "apm_panic_cooldown_sec"): "APM_PANIC_COOLDOWN_SEC",
    ("behavior", "apm_state_change_cooldown"): "APM_STATE_CHANGE_COOLDOWN",
    ("logging", "level"): "LOG_LEVEL",
    ("logging", "dir"): "LOG_DIR",
    ("logging", "retention_days"): "LOG_RETENTION_DAYS",
    ("storage", "brain_path"): "BRAIN_PATH",
    ("storage", "response_cache_path"): "RESPONSE_CACHE_PATH",
    ("storage", "state_path"): "STATE_PATH",
    ("storage", "thoughts_log_path"): "THOUGHTS_LOG_PATH",
    ("visuals", "pet_width"): "PET_WIDTH",
    ("visuals", "pet_height"): "PET_HEIGHT",
    ("visuals", "pet_corner_radius"): "PET_CORNER_RADIUS",
    ("visuals", "body_blue"): "BODY_BLUE",
    ("visuals", "body_dark"): "BODY_DARK",
    ("visuals", "eye_white"): "EYE_WHITE",
    ("visuals", "eye_pupil"): "EYE_PUPIL",
    ("visuals", "accent_yellow"): "ACCENT_YELLOW",
    ("visuals", "accent_red"): "ACCENT_RED",
    ("visuals", "bubble_bg"): "BUBBLE_BG",
    ("visuals", "bubble_border"): "BUBBLE_BORDER",
    ("visuals", "hyper_flash"): "HYPER_FLASH",
    ("visuals", "bubble_text_color"): "BUBBLE_TEXT_COLOR",
    ("visuals", "bubble_max_chars"): "BUBBLE_MAX_CHARS",
    ("visuals", "bubble_max_width"): "BUBBLE_MAX_WIDTH",
    ("visuals", "bubble_padding"): "BUBBLE_PADDING",
    ("visuals", "bubble_corner_radius"): "BUBBLE_CORNER_RADIUS",
    ("visuals", "bubble_font_size"): "BUBBLE_FONT_SIZE",
    ("visuals", "input_width"): "INPUT_WIDTH",
    ("visuals", "input_height"): "INPUT_HEIGHT",
    ("visuals", "input_y_offset"): "INPUT_Y_OFFSET",
    ("triggers", "persona_hint"): "_PERSONA_HINT",
    ("triggers", "risky_keywords"): "RISKY_KEYWORDS",
    ("triggers", "task_manager_keywords"): "TASK_MANAGER_KEYWORDS",
    ("triggers", "procrastination_domains"): "PROCRASTINATION_DOMAINS",
    ("behavior", "bubble_queue_max_size"): "BUBBLE_QUEUE_MAX_SIZE",
    ("behavior", "short_bubble_duration_ms"): "SHORT_BUBBLE_DURATION_MS",
    ("behavior", "short_bubble_char_limit"): "SHORT_BUBBLE_CHAR_LIMIT",
    ("behavior", "bubble_ms_per_char"): "BUBBLE_MS_PER_CHAR",
    ("behavior", "bubble_min_duration_ms"): "BUBBLE_MIN_DURATION_MS",
    ("behavior", "bubble_max_duration_ms"): "BUBBLE_MAX_DURATION_MS",
    ("behavior", "dialogue_max_length"): "DIALOGUE_MAX_LENGTH",
    ("visuals", "typewriter_tick_ms"): "TYPEWRITER_TICK_MS",
    ("visuals", "typewriter_chars_per_tick"): "TYPEWRITER_CHARS_PER_TICK",
    ("behavior", "squash_stretch_duration_ms"): "SQUASH_STRETCH_DURATION_MS",
    ("behavior", "min_chase_duration_ms"): "MIN_CHASE_DURATION_MS",
    ("behavior", "perimeter_fall_chance"): "PERIMETER_FALL_CHANCE",
    ("behavior", "particle_max_count"): "PARTICLE_MAX_COUNT",
    ("behavior", "shake_duration_ms"): "SHAKE_DURATION_MS",
    ("behavior", "bounce_duration_ms"): "BOUNCE_DURATION_MS",
    ("behavior", "spin_duration_ms"): "SPIN_DURATION_MS",
    ("behavior", "look_away_duration_ms"): "LOOK_AWAY_DURATION_MS",
}

# Keep _CONFIG_PATH for test compatibility
_CONFIG_PATH = CONFIG_PATH


def config_file_path():
    """Resolved daemon_config.json path (source tree or %LOCALAPPDATA% packaged)."""
    return _CONFIG_PATH

# Convenience reference for the default opencode serve URL
DEFAULT_SERVER_URL: str = "http://127.0.0.1:4096"


def _deep_merge(target: dict, source: dict) -> None:
    """Recursively merge source dict into target dict in-place."""
    import copy
    for k, v in source.items():
        if k in target and isinstance(v, dict) and isinstance(target[k], dict):
            _deep_merge(target[k], v)
        else:
            target[k] = copy.deepcopy(v) if isinstance(v, (dict, list)) else v


def _remove_file_secrets(file_cfg: dict) -> dict:
    """Drop credential fields from disk config before it can enter runtime."""
    cleaned = copy.deepcopy(file_cfg)
    for section, key in _SECRET_ENV_MAP:
        section_cfg = cleaned.get(section)
        if isinstance(section_cfg, dict):
            section_cfg.pop(key, None)
    # Legacy Firebase sections (removed 2026-12-11) may still hold plaintext
    # credentials in old config files; drop the whole section so saves purge it.
    cleaned.pop("firebase", None)
    return cleaned


def _apply_env_overrides(cfg: dict) -> dict:
    """Override config from environment variables (highest priority).
    Called after JSON file merge so .env / env vars win over file values.
    """
    for (section, subkey), (env_key, target) in _SECRET_ENV_MAP.items():
        val = _secret_value(env_key, target)
        if val:
            if section not in cfg:
                cfg[section] = {}
            cfg[section][subkey] = val
    return cfg


def validate_config(cfg: dict) -> None:
    """Validates that mandatory config fields and environmental dependencies are present."""
    missing = []

    # 1. Top-Level Structure Checks
    required_sections = ["user", "llm", "pet", "tts", "consent", "window", "mcp", "behavior", "logging", "storage", "visuals", "triggers"]
    for section in required_sections:
        if section not in cfg or not isinstance(cfg[section], dict):
            missing.append(f"Section '{section}'")

    if missing:
        raise MissingConfigurationError(f"Missing or invalid configuration sections: {', '.join(missing)}. Please restore them from assets/daemon_config_template.json.")

    # 2. Mandatory Fields
    engine = cfg.get("llm", {}).get("engine", "opencode")
    if engine not in ("opencode", "ollama"):
        missing.append("llm.engine (must be 'opencode' or 'ollama')")

    if engine == "opencode":
        if not cfg.get("llm", {}).get("model_id"):
            missing.append("llm.model_id")
        if not cfg.get("llm", {}).get("api_key") and not cfg.get("llm", {}).get("zen_api_key"):
            missing.append("llm.api_key or llm.zen_api_key")
        if not cfg.get("llm", {}).get("server_url"):
            missing.append("llm.server_url")
    if missing:
        details = f"Missing mandatory configuration fields: {', '.join(missing)}"
        if "llm.api_key or llm.zen_api_key" in missing:
            details += (
                ". Set OPENCODE_API_KEY or OPENCODE_ZEN_API_KEY in the environment "
                "or Windows Credential Manager; secrets are not stored in daemon_config.json."
            )
        raise MissingConfigurationError(details)

    # 3. Environmental Checks
    # Write access check for data dir
    data_dir = Path(__file__).parent.parent / "data"
    if data_dir.exists() and not os.access(data_dir, os.W_OK):
        raise MissingConfigurationError(f"No write permissions for data directory: {data_dir}")


def _resolve_packaged_paths(cfg: dict) -> None:
    if not getattr(sys, "frozen", False):
        return
    storage = cfg.get("storage", {})
    for key, value in list(storage.items()):
        if not isinstance(value, str) or not value:
            continue
        path = Path(value)
        if not path.is_absolute():
            name = path.name if path.parts and path.parts[0].lower() == "data" else str(path)
            storage[key] = str(STORAGE_DIR / name)
    logging_cfg = cfg.get("logging", {})
    for key in ("settings_path", "dir"):
        value = logging_cfg.get(key)
        if isinstance(value, str) and value and not Path(value).is_absolute():
            logging_cfg[key] = str(STORAGE_DIR / Path(value).name)


def load_config(*, validate: bool = True) -> dict:
    """Load configuration merging template, JSON, and environment overrides.

    Order of priority (highest to lowest):
    1. Environment variables (OPENCODE_API_KEY, OPENCODE_ZEN_API_KEY, etc.)
    2. ~/.hermes/data/daemon_config.json (if exists)
    3. assets/daemon_config_template.json (always copied on first run)
    """
    template_path = Path(__file__).parent.parent / "assets" / "daemon_config_template.json"
    if not template_path.exists():
        raise FileNotFoundError(f"Config template not found at {template_path}")

    try:
        with open(template_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except json.JSONDecodeError as e:
        raise MissingConfigurationError(f"Invalid JSON in config template at {template_path}: {e}")

    # Always create directory for the config file if missing
    data_dir = _CONFIG_PATH.parent
    data_dir.mkdir(parents=True, exist_ok=True)

    # Copy template to config file path if it doesn't exist (first-run bootstrap)
    config_file = _CONFIG_PATH
    if not config_file.exists():
        try:
            shutil.copy2(template_path, config_file)
        except Exception as e:
            raise MissingConfigurationError(f"Failed to copy config template to {config_file}: {e}")

    try:
        with open(config_file, "r", encoding="utf-8") as f:
            file_cfg = json.load(f)
    except json.JSONDecodeError as e:
        # Crash-safe fallback: a truncated main (power loss mid-save
        # pre-dates atomic writes) must not brick boot if .bak parses.
        file_cfg = None
        bak_file = Path(str(config_file) + ".bak")
        if bak_file.exists():
            try:
                with open(bak_file, "r", encoding="utf-8") as f:
                    bak_cfg = json.load(f)
                if isinstance(bak_cfg, dict):
                    file_cfg = bak_cfg
                    logger.warning("Config file corrupt; loaded backup: %s", bak_file)
            except (OSError, json.JSONDecodeError):
                file_cfg = None
        if file_cfg is None:
            raise MissingConfigurationError(f"Invalid JSON in config file at {config_file}: {e}")
    except Exception as e:
        raise MissingConfigurationError(f"Failed to read config file at {config_file}: {e}")

    # Migrate flat config keys to nested structure if present
    flat_part = {}
    nested_part = {}
    for k, v in file_cfg.items():
        if isinstance(v, dict):
            nested_part[k] = v
        else:
            flat_part[k] = v

    if flat_part:
        unflattened = unflatten_config(flat_part)
        _deep_merge(nested_part, unflattened)
        file_cfg = nested_part

    file_cfg = _remove_file_secrets(file_cfg)

    # Deep merge template and file configs (file overrides template)
    _deep_merge(cfg, file_cfg)

    # Apply environment variable overrides (highest priority)
    cfg = _apply_env_overrides(cfg)

    _resolve_packaged_paths(cfg)

    # Boot can load non-secret settings before Qt is available; callers that
    # need a usable provider must run strict validation explicitly.
    if validate:
        validate_config(cfg)

    return cfg


def flatten_config(cfg: dict) -> dict:
    """Flatten nested config dict to environment variable format.

    Args:
        cfg: Nested configuration dict with sections like "llm", "pet", etc.

    Returns:
        Dict with environment variable names as keys and config values as values.
    """
    flat = {}

    for env_var, (section, key) in FLAT_TO_NESTED.items():
        if section in cfg and key in cfg[section]:
            flat[env_var] = cfg[section][key]

    return flat


def unflatten_config(flat: dict) -> dict:
    """Convert environment variable format back to nested config.

    Args:
        flat: Dict with environment variable names as keys.

    Returns:
        Nested configuration dict with sections like "llm", "pet", etc.
    """
    cfg = {}

    for (section, key), env_var in NESTED_TO_FLAT.items():
        if env_var in flat:
            if section not in cfg:
                cfg[section] = {}
            cfg[section][key] = flat[env_var]

    return cfg


# ── Runtime Config Cache ─────────────────────────────────────────────────────

_RUNTIME_CONFIG: dict = {}

# Serializes config_get/config_set/save_config. RLock (was a plain Lock):
# config_get now takes it too, and a caller already holding it on the same
# thread (e.g. nested save via a callback) must not self-deadlock.
_SAVE_LOCK = threading.RLock()


def _init_runtime_config() -> None:
    """Load config into the runtime cache once at module import."""
    global _RUNTIME_CONFIG
    try:
        loaded = load_config()
        _RUNTIME_CONFIG.update(loaded)
    except Exception:
        logger.debug("_init_runtime_config: could not load (first-run safe)")


def config_get(key_path: str, default=None):
    """Read a dot-path value from _RUNTIME_CONFIG without disk I/O.

    Examples:
        config_get("pet.chattiness")          # returns 5
        config_get("behavior.dnd_enabled")    # returns False
        config_get("missing.key", default=3)  # returns 3
    """
    parts = key_path.split(".")
    # Hold the save lock for the whole traversal: save_config rebuilds
    # _RUNTIME_CONFIG under the same lock, so a reader can never observe
    # the momentarily-empty/partial dict mid-rebuild.
    with _SAVE_LOCK:
        node = _RUNTIME_CONFIG
        for part in parts:
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


def config_set(key_path: str, value) -> None:
    """Write a dot-path value into _RUNTIME_CONFIG and persist asynchronously.

    Creates nested dicts as needed.  The disk write runs on a daemon thread so
    callers never block on I/O.
    """
    parts = key_path.split(".")
    # Mutate under the save lock: save_config snapshots/rebuilds
    # _RUNTIME_CONFIG under the same lock, so an unlocked mutation here could
    # be lost (or snapshot mid-rebuild) by a concurrent async save.
    with _SAVE_LOCK:
        node = _RUNTIME_CONFIG
        for part in parts[:-1]:
            if part not in node or not isinstance(node[part], dict):
                node[part] = {}
            node = node[part]
        node[parts[-1]] = value
    threading.Thread(target=_async_save, daemon=True).start()


def _async_save() -> None:
    """Persist the current _RUNTIME_CONFIG to disk (daemon thread entry)."""
    try:
        save_config(_RUNTIME_CONFIG)
    except Exception as exc:
        logger.warning("config async save failed: %s", exc)


# ── Session store (non-persisted, GIL-safe, flat key-value) ─────────────────
# For boot-time state shared across modules without disk I/O or circular imports.
# RULES:
#   - Keys must be flat strings (no dots). Values must be simple types (bool/str/int).
#   - The CPython GIL makes single flat-key assignment atomic. Do not store nested dicts.
#   - This dict is never written to daemon_config.json.

_SESSION: dict = {}


def session_set(key: str, value) -> None:
    """Write *value* to the in-memory session store. Never persisted to disk."""
    _SESSION[key] = value


def session_get(key: str, default=None):
    """Read from the session store. Returns *default* if *key* is absent."""
    return _SESSION.get(key, default)


_TMP_COUNTER = itertools.count()


def _unique_tmp_path(target: Path) -> Path:
    """Unique temp sibling (pid/thread/counter) — mirrors persistence.py."""
    return target.with_name(
        f"{target.name}.tmp.{os.getpid()}.{threading.get_ident()}.{next(_TMP_COUNTER)}"
    )


def _write_config_atomic(save_path: Path, disk_cfg: dict) -> None:
    """Atomic config write: unique tmp + flush/fsync + replace, then
    refresh .bak by copying the new main (never moving it, so a crash
    mid-save always leaves one good file). Mirrors persistence._write_atomic."""
    tmp_path = _unique_tmp_path(save_path)
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(disk_cfg, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, save_path)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    bak_path = Path(str(save_path) + ".bak")
    bak_tmp = _unique_tmp_path(bak_path)
    try:
        with open(save_path, "rb") as src, open(bak_tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        os.replace(bak_tmp, bak_path)
    except OSError as e:
        logger.warning("Config backup refresh failed: %s", e)
    finally:
        try:
            os.unlink(bak_tmp)
        except OSError:
            pass


def save_config(cfg: dict, path=None) -> None:
    """Write *cfg* to the JSON config file, creating parent dirs on demand.

    Serialized + snapshot-first: config_set saves run on background threads
    and _RUNTIME_CONFIG is rebuilt at the end of each save; without
    the lock a concurrent save could deep-copy the momentarily-empty runtime
    dict and truncate the file to a single section. config_get takes the
    same (RLock) lock, so readers never observe the rebuild either.
    """
    save_path = path or CONFIG_PATH
    with _SAVE_LOCK:
        snapshot = copy.deepcopy(cfg)
        try:
            if save_path == CONFIG_PATH:
                for (section, key), (_, target) in _SECRET_ENV_MAP.items():
                    value = snapshot.get(section, {}).get(key, "") if isinstance(snapshot.get(section), dict) else ""
                    if value and _credential_manager_value(target) != str(value):
                        _store_credential(target, str(value))
                    elif not value and _credential_manager_value(target):
                        # Cleared in Settings: delete the stored copy too,
                        # or it resurrects on the next boot (audit 26).
                        _delete_credential(target)
            disk_cfg = _remove_file_secrets(snapshot)
            save_path.parent.mkdir(parents=True, exist_ok=True)
            _write_config_atomic(save_path, disk_cfg)
            if save_path == CONFIG_PATH:
                # Reconcile in place (delete vanished keys + update) rather
                # than clear()+update(): the dict identity is preserved and
                # even an unlocked direct reader never sees an empty config.
                fresh = copy.deepcopy(snapshot)
                for key in list(_RUNTIME_CONFIG):
                    if key not in fresh:
                        del _RUNTIME_CONFIG[key]
                _RUNTIME_CONFIG.update(fresh)
        except Exception as e:
            logger.error("Failed to save config: %s", e)
            raise


# Initialise cache at module import
_init_runtime_config()
