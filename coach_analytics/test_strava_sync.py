import datetime as dt
import json
from pathlib import Path

from coach_analytics.strava_sync import StravaSync, normalized_scopes


def test_scope_normalization():
    assert normalized_scopes("activity:read_all,activity:write") == {"activity:read_all", "activity:write"}


def test_exact_and_conservative_activity_matching():
    remote = [{"id": 123, "start_date_local": "2026-11-01T10:00:00", "moving_time": 3600}]
    exact = {"strava_id": "123", "start": "", "duration": 0}
    assert StravaSync._match(exact, remote)["id"] == 123
    fallback = {"strava_id": "", "start": "2026-11-01T10:02:00", "duration": 3550}
    assert StravaSync._match(fallback, remote)["id"] == 123


def test_status_requires_write_scopes(tmp_path: Path):
    credentials = tmp_path / "private_config" / "strava_credentials.json"
    credentials.parent.mkdir()
    credentials.write_text(json.dumps({"client_id": 1, "client_secret": "secret"}))
    tokens = tmp_path / "3_Intervals_Download" / ".coach_analytics" / "strava_tokens.json"
    tokens.parent.mkdir(parents=True)
    tokens.write_text(json.dumps({"refresh_token": "r", "scope": "read"}))
    sync = StravaSync(tmp_path)
    assert sync.status()["connected"] is True
    assert sync.status()["write_enabled"] is False


def test_inactive_application_is_recorded(tmp_path: Path):
    credentials = tmp_path / "private_config" / "strava_credentials.json"
    credentials.parent.mkdir()
    credentials.write_text(json.dumps({"client_id": 1, "client_secret": "secret"}))
    tokens = tmp_path / "3_Intervals_Download" / ".coach_analytics" / "strava_tokens.json"
    tokens.parent.mkdir(parents=True)
    tokens.write_text(json.dumps({"refresh_token": "r", "access_token": "a", "expires_at": 9999999999, "scope": "activity:read_all activity:write"}))
    sync = StravaSync(tmp_path)
    sync._set_application_status("inactive")
    assert sync.status()["application_active"] is False
