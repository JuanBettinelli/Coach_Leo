from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable


API_BASE = "https://www.strava.com/api/v3"
TOKEN_URL = "https://www.strava.com/oauth/token"
AUTHORIZE_URL = "https://www.strava.com/oauth/authorize"
REQUIRED_SCOPES = {"activity:read_all", "activity:write"}


class StravaError(RuntimeError):
    pass


class StravaApplicationInactive(StravaError):
    pass


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def atomic_private_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def normalized_scopes(value: Any) -> set[str]:
    if isinstance(value, list):
        return {str(item) for item in value}
    return {item for item in str(value or "").replace(",", " ").split() if item}


class StravaSync:
    def __init__(self, root: Path, request: Callable[..., Any] | None = None):
        self.root = root
        self.credentials_path = root / "private_config" / "strava_credentials.json"
        self.tokens_path = root / "3_Intervals_Download" / ".coach_analytics" / "strava_tokens.json"
        self.manifest_path = root / "3_Intervals_Download" / ".coach_analytics" / "strava_sync_manifest.json"
        self._oauth_state: str | None = None
        self._request_override = request

    def credentials(self) -> dict[str, Any] | None:
        value = read_json(self.credentials_path)
        if not isinstance(value, dict) or not value.get("client_id") or not value.get("client_secret"):
            return None
        if str(value.get("client_secret")).startswith("REPLACE_"):
            return None
        try:
            os.chmod(self.credentials_path, 0o600)
        except OSError:
            pass
        value.setdefault("redirect_uri", "http://localhost:8765/api/strava/callback")
        return value

    def tokens(self) -> dict[str, Any] | None:
        value = read_json(self.tokens_path)
        return value if isinstance(value, dict) and value.get("refresh_token") else None

    def status(self) -> dict[str, Any]:
        token = self.tokens()
        scopes = sorted(normalized_scopes(token.get("scope"))) if token else []
        return {
            "configured": self.credentials() is not None,
            "connected": token is not None,
            "write_enabled": REQUIRED_SCOPES.issubset(scopes),
            "application_active": token.get("application_status") != "inactive" if token else None,
            "scopes": scopes,
            "expires_at": token.get("expires_at") if token else None,
            "credentials_path": str(self.credentials_path),
            "tokens_path": str(self.tokens_path),
        }

    def authorization_url(self) -> str:
        credentials = self.credentials()
        if not credentials:
            raise StravaError(f"Add Client ID and Client Secret to {self.credentials_path}")
        self._oauth_state = secrets.token_urlsafe(32)
        query = urllib.parse.urlencode({
            "client_id": credentials["client_id"],
            "redirect_uri": credentials["redirect_uri"],
            "response_type": "code",
            "approval_prompt": "force",
            "scope": ",".join(sorted(REQUIRED_SCOPES)),
            "state": self._oauth_state,
        })
        return f"{AUTHORIZE_URL}?{query}"

    def complete_authorization(self, code: str, state: str, scope: str) -> dict[str, Any]:
        if not self._oauth_state or not secrets.compare_digest(state, self._oauth_state):
            raise StravaError("OAuth state did not match; start the Strava connection again")
        credentials = self.credentials()
        if not credentials:
            raise StravaError("Strava credentials are not configured")
        accepted = normalized_scopes(scope)
        if not REQUIRED_SCOPES.issubset(accepted):
            raise StravaError(f"Strava granted {', '.join(sorted(accepted)) or 'no scopes'}, but activity:read_all and activity:write are required")
        token = self._http_json("POST", TOKEN_URL, form={"client_id": credentials["client_id"], "client_secret": credentials["client_secret"], "code": code, "grant_type": "authorization_code"}, authenticated=False)
        token["scope"] = token.get("scope") or " ".join(sorted(accepted))
        atomic_private_json(self.tokens_path, token)
        self._oauth_state = None
        return self.status()

    def access_token(self) -> str:
        credentials, token = self.credentials(), self.tokens()
        if not credentials or not token:
            raise StravaError("Strava is not connected")
        scopes = normalized_scopes(token.get("scope"))
        if not REQUIRED_SCOPES.issubset(scopes):
            raise StravaError("Reconnect Strava with activity:read_all and activity:write")
        if int(token.get("expires_at") or 0) <= int(dt.datetime.now(dt.timezone.utc).timestamp()) + 3600:
            token = self._http_json("POST", TOKEN_URL, form={"client_id": credentials["client_id"], "client_secret": credentials["client_secret"], "grant_type": "refresh_token", "refresh_token": token["refresh_token"]}, authenticated=False)
            token["scope"] = token.get("scope") or " ".join(sorted(scopes))
            atomic_private_json(self.tokens_path, token)
        return str(token["access_token"])

    def _http_json(self, method: str, url: str, *, form: dict[str, Any] | None = None, payload: dict[str, Any] | None = None, authenticated: bool = True) -> Any:
        if self._request_override:
            return self._request_override(method, url, form=form, payload=payload, authenticated=authenticated)
        data = None
        headers = {"Accept": "application/json", "User-Agent": "Coach-Leo/1.0"}
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        if authenticated:
            headers["Authorization"] = f"Bearer {self.access_token()}"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
                result = json.loads(body) if body else {}
                if authenticated:
                    self._set_application_status("active")
                return result
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            if exc.code == 403 and '"field":"Status"' in detail.replace(" ", "") and '"code":"Inactive"' in detail.replace(" ", ""):
                self._set_application_status("inactive")
                raise StravaApplicationInactive("Strava application inactive: the app-owning Strava account needs an active subscription, then the app must be reactivated in Strava API Settings") from exc
            raise StravaError(f"Strava API returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise StravaError(f"Could not reach Strava: {exc.reason}") from exc

    def _set_application_status(self, status: str) -> None:
        token = self.tokens()
        if token and token.get("application_status") != status:
            token["application_status"] = status
            atomic_private_json(self.tokens_path, token)

    @staticmethod
    def _hash(name: str, description: str) -> str:
        return hashlib.sha256(json.dumps([name, description], ensure_ascii=False).encode()).hexdigest()

    def _local_recent(self, cutoff: dt.date) -> list[dict[str, Any]]:
        rows = []
        for path in (self.root / "3_Intervals_Download").rglob("summary.json"):
            value = read_json(path)
            if not isinstance(value, dict):
                continue
            date_text = str(value.get("start_date_local") or value.get("start_date") or "")[:10]
            try:
                date = dt.date.fromisoformat(date_text)
            except ValueError:
                continue
            if date < cutoff:
                continue
            rows.append({"path": path, "date": date, "id": str(value.get("id") or ""), "strava_id": str(value.get("strava_id") or value.get("external_id") or ""), "name": str(value.get("name") or "").strip(), "description": str(value.get("description") or "").strip(), "start": str(value.get("start_date_local") or value.get("start_date") or ""), "duration": float(value.get("moving_time") or value.get("elapsed_time") or 0), "sport": str(value.get("type") or value.get("sport_type") or "")})
        return rows

    def _remote_recent(self, cutoff: dt.date) -> list[dict[str, Any]]:
        after = int(dt.datetime.combine(cutoff, dt.time.min, tzinfo=dt.timezone.utc).timestamp())
        rows = []
        for page in range(1, 4):
            query = urllib.parse.urlencode({"after": after, "page": page, "per_page": 100})
            batch = self._http_json("GET", f"{API_BASE}/athlete/activities?{query}")
            if not isinstance(batch, list):
                raise StravaError("Strava returned an invalid activity list")
            rows.extend(batch)
            if len(batch) < 100:
                break
        return rows

    @staticmethod
    def _match(local: dict[str, Any], remote: list[dict[str, Any]]) -> dict[str, Any] | None:
        if local["strava_id"].isdigit():
            exact = next((row for row in remote if str(row.get("id")) == local["strava_id"]), None)
            if exact:
                return exact
        try:
            local_start = dt.datetime.fromisoformat(local["start"].replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            return None
        matches = []
        for row in remote:
            try:
                remote_start = dt.datetime.fromisoformat(str(row.get("start_date_local") or "").replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                continue
            time_delta = abs((remote_start - local_start).total_seconds())
            duration_delta = abs(float(row.get("moving_time") or row.get("elapsed_time") or 0) - local["duration"])
            if time_delta <= 300 and duration_delta <= max(120, local["duration"] * 0.10):
                matches.append(row)
        return matches[0] if len(matches) == 1 else None

    def sync_recent(self, days: int = 21) -> str:
        status = self.status()
        if not status["configured"]:
            return f"Strava metadata sync skipped: add credentials to {self.credentials_path}"
        if not status["connected"] or not status["write_enabled"]:
            return "Strava metadata sync skipped: connect Strava in the Coach Leo dashboard"
        cutoff = dt.datetime.now().astimezone().date() - dt.timedelta(days=days - 1)
        local, remote = self._local_recent(cutoff), self._remote_recent(cutoff)
        manifest = read_json(self.manifest_path, {"schema": 1, "activities": {}})
        saved = manifest.setdefault("activities", {})
        updated = unchanged = unmatched = failed = 0
        errors = []
        for activity in local:
            match = self._match(activity, remote)
            if not match:
                unmatched += 1
                continue
            strava_id = str(match["id"])
            desired_hash = self._hash(activity["name"], activity["description"])
            if saved.get(strava_id, {}).get("hash") == desired_hash:
                unchanged += 1
                continue
            payload = {"name": activity["name"]}
            if activity["description"]:
                payload["description"] = activity["description"]
            try:
                self._http_json("PUT", f"{API_BASE}/activities/{strava_id}", payload=payload)
            except StravaError as exc:
                failed += 1
                errors.append(f"{activity['date']} {activity['name']}: {exc}")
                continue
            saved[strava_id] = {"hash": desired_hash, "intervals_id": activity["id"], "synced_at": dt.datetime.now(dt.timezone.utc).isoformat()}
            updated += 1
        manifest["updated_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        atomic_private_json(self.manifest_path, manifest)
        summary = f"Strava metadata sync: {updated} updated, {unchanged} unchanged, {unmatched} unmatched, {failed} failed (since {cutoff})"
        return summary + (("\n" + "\n".join(errors[:10])) if errors else "")
