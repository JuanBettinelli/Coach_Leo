"""Shared keyboard mappings for Zwift Play and Zwift Click controllers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from project_paths import CONTROLLER_CONFIG_PATH


DEFAULT_CONFIG_PATH = CONTROLLER_CONFIG_PATH
SCHEMA_VERSION = 1

PLAY_LEFT_BUTTONS = ("Up", "Left", "Right", "Down", "Side", "On/Off", "Steer_Left", "Brake_Left")
PLAY_RIGHT_BUTTONS = ("Y", "Z", "A", "B", "Side", "On/Off", "Steer_Right", "Brake_Right")
CLICK_BUTTONS = ("Plus", "Minus")
RIDE_BUTTONS = (
    "Left", "Up", "Right", "Down", "A", "B", "Y", "Z",
    "ShiftUpLeft", "ShiftDownLeft", "PowerUpLeft", "OnOffLeft",
    "ShiftUpRight", "ShiftDownRight", "PowerUpRight", "OnOffRight",
    "AnalogLeftNegative", "AnalogLeftPositive", "AnalogRightNegative", "AnalogRightPositive",
)
PROFILE_BUTTONS = {
    "zwift_play_left": PLAY_LEFT_BUTTONS,
    "zwift_play_right": PLAY_RIGHT_BUTTONS,
    "zwift_click": CLICK_BUTTONS,
    "zwift_ride": RIDE_BUTTONS,
}
PROFILE_LABELS = {
    "zwift_play_left": "Zwift Play — left controller",
    "zwift_play_right": "Zwift Play — right controller",
    "zwift_click": "Zwift Click",
    "zwift_ride": "Zwift Ride handlebars",
}

DEFAULT_MAPPINGS: dict[str, dict[str, str]] = {
    "zwift_play_left": {
        "Up": "up",
        "Left": "left",
        "Right": "right",
        "Down": "down",
        "Side": "q",
        "On/Off": "escape",
        "Steer_Left": "left",
        "Brake_Left": "b",
    },
    "zwift_play_right": {
        "Y": "x",
        "Z": "y",
        "A": "a",
        "B": "b",
        "Side": "e",
        "On/Off": "enter",
        "Steer_Right": "right",
        "Brake_Right": "b",
    },
    "zwift_click": {"Plus": "right", "Minus": "left"},
    "zwift_ride": {
        "Left": "left", "Up": "up", "Right": "right", "Down": "down",
        "A": "a", "B": "b", "Y": "x", "Z": "y",
        "ShiftUpLeft": "e", "ShiftDownLeft": "q", "PowerUpLeft": "space", "OnOffLeft": "escape",
        "ShiftUpRight": "right", "ShiftDownRight": "left", "PowerUpRight": "enter", "OnOffRight": "escape",
        "AnalogLeftNegative": "left", "AnalogLeftPositive": "right",
        "AnalogRightNegative": "b", "AnalogRightPositive": "a",
    },
}

KEY_NAME_ALIASES = {
    "escape": "esc",
    "return": "enter",
    "spacebar": "space",
}


def normalize_key_name(key_name: str) -> str:
    normalized = key_name.strip().lower()
    return KEY_NAME_ALIASES.get(normalized, normalized)


class ControllerConfigError(RuntimeError):
    pass


def default_config() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "settings": {"vibration_enabled": True},
        "mappings": {profile: dict(mapping) for profile, mapping in DEFAULT_MAPPINGS.items()},
    }


def load_controller_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if not path.exists():
        return default_config()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ControllerConfigError(f"Could not read controller configuration {path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
        raise ControllerConfigError(f"Unsupported controller configuration schema in {path}")
    mappings = raw.get("mappings")
    if not isinstance(mappings, dict):
        raise ControllerConfigError(f"Missing mappings object in {path}")

    settings = raw.get("settings")
    vibration_enabled = settings.get("vibration_enabled", True) if isinstance(settings, dict) else True
    normalized = {
        "schema_version": SCHEMA_VERSION,
        "settings": {"vibration_enabled": bool(vibration_enabled)},
        "mappings": {},
    }
    for profile, buttons in PROFILE_BUTTONS.items():
        value = mappings.get(profile)
        if not isinstance(value, dict):
            normalized["mappings"][profile] = dict(DEFAULT_MAPPINGS[profile])
            continue
        if profile == "zwift_play_left":
            value = dict(value)
            for old, new in {"Y": "Up", "Z": "Left", "A": "Right", "B": "Down"}.items():
                if old in value and new not in value:
                    value[new] = value[old]
            value.setdefault("Steer_Left", value.get("left_paddle") or value.get("right_paddle") or "left")
            value.setdefault("Brake_Left", value.get("brake_paddle") or "b")
        elif profile == "zwift_play_right":
            value = dict(value)
            value.setdefault("Steer_Right", value.get("right_paddle") or value.get("left_paddle") or "right")
            value.setdefault("Brake_Right", value.get("brake_paddle") or "b")
        normalized["mappings"][profile] = {
            button: key
            for button, key in value.items()
            if button in buttons and isinstance(key, str) and key.strip()
        }
    return normalized


def mappings(path: Path | None = None) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    if path is None:
        from game_control_profiles import load_profiles
        profiles = load_profiles()
        active = profiles["profiles"][profiles["active_profile"]]
        values = active["controller_mappings"]
    else:
        values = load_controller_config(path)["mappings"]
    return (
        dict(values["zwift_play_left"]),
        dict(values["zwift_play_right"]),
        dict(values["zwift_click"]),
    )


def vibration_enabled(path: Path | None = None) -> bool:
    if path is None:
        from game_control_profiles import load_profiles
        profiles = load_profiles()
        active = profiles["profiles"][profiles["active_profile"]]
        return bool(active.get("vibration_enabled", True))
    return bool(load_controller_config(path)["settings"]["vibration_enabled"])


def ride_mapping(path: Path | None = None) -> dict[str, str]:
    if path is None:
        from game_control_profiles import load_profiles
        profiles = load_profiles()
        active = profiles["profiles"][profiles["active_profile"]]
        return dict(active["controller_mappings"].get("zwift_ride", DEFAULT_MAPPINGS["zwift_ride"]))
    return dict(load_controller_config(path)["mappings"]["zwift_ride"])
