"""Canonical filesystem locations for the Coach Leo indoor-trainer module."""

from pathlib import Path


TRAINER_ROOT = Path(__file__).resolve().parent
AI_COACH_ROOT = TRAINER_ROOT.parent

DEVICE_CONFIG_PATH = TRAINER_ROOT / "devices.json"
CONTROLLER_CONFIG_PATH = TRAINER_ROOT / "controller_mapping.json"
RECORDINGS_DIR = TRAINER_ROOT / "recordings"
PLANS_DIR = AI_COACH_ROOT / "plans"
WORKOUT_CATALOG_DIR = AI_COACH_ROOT / "workout_catalog"
INTERVALS_TOOL_DIR = AI_COACH_ROOT / "intervals_icu_tool"

