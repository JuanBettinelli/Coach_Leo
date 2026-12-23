"""Persistent, safely evaluated sensor-to-key control profiles."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from project_paths import TRAINER_ROOT


DEFAULT_PATH = TRAINER_ROOT / "game_control_profiles.json"
SIGNALS = ("power", "cadence", "heart_rate")
NAMED_KEYS = {"up", "down", "left", "right", "space", "enter", "escape", "tab", "backspace", "shift", "ctrl", "alt"}
CONTROLLER_BUTTONS = {
    "zwift_play_left": ("Up", "Left", "Right", "Down", "Side", "On/Off", "Steer_Left", "Brake_Left"),
    "zwift_play_right": ("Y", "Z", "A", "B", "Side", "On/Off", "Steer_Right", "Brake_Right"),
    "zwift_click": ("Plus", "Minus"),
    "zwift_ride": (
        "Left", "Up", "Right", "Down", "A", "B", "Y", "Z",
        "ShiftUpLeft", "ShiftDownLeft", "PowerUpLeft", "OnOffLeft",
        "ShiftUpRight", "ShiftDownRight", "PowerUpRight", "OnOffRight",
        "AnalogLeftNegative", "AnalogLeftPositive", "AnalogRightNegative", "AnalogRightPositive",
    ),
}
DEFAULT_CONTROLLER_MAPPINGS = {
    "zwift_play_left": {"Up": "up", "Left": "left", "Right": "right", "Down": "down", "Side": "q", "On/Off": "escape", "Steer_Left": "left", "Brake_Left": "b"},
    "zwift_play_right": {"Y": "x", "Z": "y", "A": "a", "B": "b", "Side": "e", "On/Off": "enter", "Steer_Right": "right", "Brake_Right": "b"},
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
DEFAULT_CONFIG = {
    "version": 1,
    "active_profile": "Mario Kart",
    "profiles": {
        "Mario Kart": {
            "controller_mappings": DEFAULT_CONTROLLER_MAPPINGS,
            "vibration_enabled": True,
            "power": "",
            "cadence": "cadence < 30: b\ncadence > 65 and cadence <= 100: a\ncadence > 100: a + up",
            "heart_rate": "",
        }
    },
}


class ControlRuleError(ValueError):
    pass


def load_profiles(path: Path = DEFAULT_PATH) -> dict[str, Any]:
    if not path.exists():
        return json.loads(json.dumps(DEFAULT_CONFIG))
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("profiles"), dict):
        raise ControlRuleError("Control profile file has no profiles object")
    for profile in data["profiles"].values():
        if not isinstance(profile, dict):
            continue
        mappings = profile.setdefault("controller_mappings", {})
        left = mappings.get("zwift_play_left")
        if isinstance(left, dict):
            for old, new in {"Y": "Up", "Z": "Left", "A": "Right", "B": "Down"}.items():
                if old in left and new not in left:
                    left[new] = left[old]
                left.pop(old, None)
            left.setdefault("Steer_Left", left.get("left_paddle") or left.get("right_paddle") or "left")
            left.setdefault("Brake_Left", left.get("brake_paddle") or "b")
            for old in ("left_paddle", "right_paddle", "brake_paddle"):
                left.pop(old, None)
        right = mappings.get("zwift_play_right")
        if isinstance(right, dict):
            right.setdefault("Steer_Right", right.get("right_paddle") or right.get("left_paddle") or "right")
            right.setdefault("Brake_Right", right.get("brake_paddle") or "b")
            for old in ("left_paddle", "right_paddle", "brake_paddle"):
                right.pop(old, None)
        for controller, defaults in DEFAULT_CONTROLLER_MAPPINGS.items():
            values = mappings.setdefault(controller, {})
            if not isinstance(values, dict):
                mappings[controller] = dict(defaults); continue
            for button, key in defaults.items(): values.setdefault(button, key)
    return data


def save_profiles(data: dict[str, Any], path: Path = DEFAULT_PATH) -> None:
    validate_profiles(data)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _normalize_condition(text: str) -> str:
    text = re.sub(r"(?<![<>!])=<", "<=", text)
    text = re.sub(r"(?<![<>!])=>", ">=", text)
    text = text.replace("<>", "!=")
    return re.sub(r"(?<![<>=!])=(?!=)", "==", text)


def _validate_expression(node: ast.AST, signal: str) -> None:
    allowed = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.Compare,
               ast.Name, ast.Load, ast.Constant, ast.Lt, ast.LtE, ast.Eq, ast.GtE, ast.Gt, ast.NotEq)
    for child in ast.walk(node):
        if not isinstance(child, allowed):
            raise ControlRuleError(f"Unsupported expression element: {type(child).__name__}")
        if isinstance(child, ast.Name) and child.id != signal:
            raise ControlRuleError(f"Use only {signal!r} in this rule box")
        if isinstance(child, ast.Constant) and not isinstance(child.value, (int, float, bool)):
            raise ControlRuleError("Only numeric constants are allowed")


def parse_rules(text: str, signal: str) -> list[tuple[object, set[str]]]:
    if signal not in SIGNALS:
        raise ControlRuleError(f"Unknown signal {signal!r}")
    rules = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ControlRuleError(f"{signal} line {number}: expected 'condition: key + key'")
        condition, action = (part.strip() for part in line.split(":", 1))
        try:
            tree = ast.parse(_normalize_condition(condition), mode="eval")
        except SyntaxError as exc:
            raise ControlRuleError(f"{signal} line {number}: invalid condition") from exc
        _validate_expression(tree, signal)
        keys = {key.strip().lower() for key in action.split("+") if key.strip()}
        if not keys:
            raise ControlRuleError(f"{signal} line {number}: at least one key is required")
        if any(not re.fullmatch(r"[a-z0-9_]+", key) for key in keys):
            raise ControlRuleError(f"{signal} line {number}: invalid key name")
        if any(len(key) != 1 and key not in NAMED_KEYS for key in keys):
            raise ControlRuleError(f"{signal} line {number}: unsupported key name")
        rules.append((compile(tree, f"<{signal}-control>", "eval"), keys))
    return rules


def validate_profiles(data: dict[str, Any]) -> None:
    profiles = data.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise ControlRuleError("At least one control profile is required")
    if data.get("active_profile") not in profiles:
        raise ControlRuleError("Active control profile does not exist")
    for name, profile in profiles.items():
        if not str(name).strip() or not isinstance(profile, dict):
            raise ControlRuleError("Every profile needs a name and rule object")
        for signal in SIGNALS:
            parse_rules(str(profile.get(signal) or ""), signal)
        mappings = profile.get("controller_mappings")
        if not isinstance(mappings, dict):
            raise ControlRuleError(f"Profile {name!r} has no controller mappings")
        for controller, buttons in CONTROLLER_BUTTONS.items():
            values = mappings.get(controller)
            if not isinstance(values, dict):
                raise ControlRuleError(f"Profile {name!r} has no {controller} mapping")
            for button, key in values.items():
                if button not in buttons or not isinstance(key, str) or not key.strip():
                    raise ControlRuleError(f"Invalid {controller} mapping in profile {name!r}")


class ControlProfileEvaluator:
    def __init__(self, profile: dict[str, Any]):
        self.rules = {signal: parse_rules(str(profile.get(signal) or ""), signal) for signal in SIGNALS}

    def keys(self, values: dict[str, Any]) -> set[str]:
        result: set[str] = set()
        for signal, rules in self.rules.items():
            value = values.get(signal)
            if value is None:
                continue
            for expression, keys in rules:
                if bool(eval(expression, {"__builtins__": {}}, {signal: float(value)})):
                    result.update(keys)
        return result


def active_evaluator(path: Path = DEFAULT_PATH) -> ControlProfileEvaluator:
    data = load_profiles(path)
    return ControlProfileEvaluator(data["profiles"][data["active_profile"]])
