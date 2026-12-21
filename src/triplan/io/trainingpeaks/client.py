"""TrainingPeaks REST client: auth, jitter, retry/backoff and the live-write gate (ADR-039).

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

import os
import random
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from triplan.io.trainingpeaks.common import USER_AGENT, logger

# ============================================================================
# 3. API Ingestion Client (TrainingPeaksClient)
# ============================================================================

LIVE_WRITES_ENV = "TRIPLAN_TP_LIVE_WRITES"


class LiveWritesDisabledError(RuntimeError):
    """Raised when a live TrainingPeaks calendar write is attempted without explicit opt-in."""


def live_calendar_writes_enabled() -> bool:
    """True only when ``TRIPLAN_TP_LIVE_WRITES=1`` (TASK-078 keeps live writes off by default)."""
    return os.getenv(LIVE_WRITES_ENV, "").strip() == "1"


def require_live_calendar_writes() -> None:
    if not live_calendar_writes_enabled():
        raise LiveWritesDisabledError(
            f"Live TrainingPeaks calendar writes are disabled. Set {LIVE_WRITES_ENV}=1 in the environment "
            "(deliberately, per run) and pass --push to enable them. Dry run is the default."
        )


class TrainingPeaksClient:
    """Client for TrainingPeaks private REST API with rate limiting and exponential backoff."""

    BASE_URL = "https://tpapi.trainingpeaks.com/exerciselibrary/v1"
    CALENDAR_BASE_URL = "https://tpapi.trainingpeaks.com/fitness/v6"
    USER_INFO_URL = "https://tpapi.trainingpeaks.com/users/v3/user"

    def __init__(
        self,
        auth_cookie: str,
        library_id: Optional[int] = None,
        jitter_range: Tuple[float, float] = (1.0, 3.0),
    ):
        self.auth_cookie = auth_cookie.strip('"').strip("'")
        self.library_id = int(library_id) if library_id is not None else None
        lo, hi = float(jitter_range[0]), float(jitter_range[1])
        if lo < 1.0 or hi < lo:
            raise ValueError(f"jitter_range must satisfy 1.0 <= min <= max, got {jitter_range}")
        self.jitter_range: Tuple[float, float] = (lo, hi)
        self.session = requests.Session()
        self.session.headers.update({
            "Cookie": f"Production_tpAuth={self.auth_cookie}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "Origin": "https://app.trainingpeaks.com",
            "Referer": "https://app.trainingpeaks.com/",
        })
        self.last_request_time = 0.0

    def _rate_limit(self) -> None:
        """Enforce 1.0-3.0s random jitter between consecutive requests."""
        target_interval = random.uniform(*self.jitter_range)
        if self.last_request_time > 0.0:
            elapsed = time.time() - self.last_request_time
            if elapsed < target_interval:
                time.sleep(target_interval - elapsed)
        self.last_request_time = time.time()

    def get_library_items(self) -> Tuple[bool, List[Dict[str, Any]]]:
        """Fetch all existing workout items currently in the exercise library.
        Returns (success, items)."""
        self._rate_limit()
        url = f"{self.BASE_URL}/libraries/{self.library_id}/items"
        logger.info("Fetching existing library items from TrainingPeaks...")
        try:
            resp = self.session.get(url, timeout=30)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    return True, data
                elif isinstance(data, dict) and "items" in data:
                    return True, data["items"]
                return True, []
            elif resp.status_code == 401:
                logger.error("Authentication failed (HTTP 401 Unauthorized). Your TP_AUTH_COOKIE has expired.")
                return False, []
            else:
                logger.warning("Failed to fetch library items (status %d): %s", resp.status_code, resp.text[:200])
                return False, []
        except Exception as e:
            logger.warning("Error fetching library items: %s", e)
            return False, []

    def upload_workout(self, payload: Dict[str, Any], max_retries: int = 5) -> Tuple[bool, str]:
        """
        Upload a single workout payload to the exercise library with exponential backoff
        on HTTP 429 and HTTP 5xx errors.
        """
        url = f"{self.BASE_URL}/libraries/{self.library_id}/items"
        backoff_sec = 1.0

        for attempt in range(1, max_retries + 1):
            self._rate_limit()
            try:
                resp = self.session.post(url, json=payload, timeout=30)
                if resp.status_code in (200, 201):
                    item_id = resp.json().get("exerciseLibraryItemId", "N/A")
                    return True, f"Item created (ID: {item_id})"

                if resp.status_code in (429, 500, 502, 503, 504):
                    logger.warning(
                        "HTTP %d on attempt %d/%d for '%s'. Backing off for %.1fs...",
                        resp.status_code, attempt, max_retries, payload.get("itemName"), backoff_sec
                    )
                    time.sleep(backoff_sec)
                    backoff_sec *= 2.0
                    continue

                # Non-retriable error
                return False, f"HTTP {resp.status_code}: {resp.text[:300]}"

            except requests.RequestException as e:
                logger.warning(
                    "Network error on attempt %d/%d for '%s': %s. Retrying in %.1fs...",
                    attempt, max_retries, payload.get("itemName"), e, backoff_sec
                )
                time.sleep(backoff_sec)
                backoff_sec *= 2.0

        return False, f"Failed after {max_retries} attempts."

    def update_workout(self, item_id: int, payload: Dict[str, Any], max_retries: int = 5) -> Tuple[bool, str]:
        """Update an existing workout item in-place via PUT with exponential backoff."""
        url = f"{self.BASE_URL}/libraries/{self.library_id}/items/{item_id}"
        backoff_sec = 1.0

        for attempt in range(1, max_retries + 1):
            self._rate_limit()
            try:
                resp = self.session.put(url, json=payload, timeout=30)
                if resp.status_code in (200, 204):
                    return True, f"Item updated (ID: {item_id})"

                if resp.status_code in (429, 500, 502, 503, 504):
                    logger.warning(
                        "HTTP %d on attempt %d/%d for updating '%s'. Backing off for %.1fs...",
                        resp.status_code, attempt, max_retries, payload.get("itemName"), backoff_sec
                    )
                    time.sleep(backoff_sec)
                    backoff_sec *= 2.0
                    continue

                return False, f"HTTP {resp.status_code}: {resp.text[:300]}"

            except requests.RequestException as e:
                logger.warning(
                    "Network error on attempt %d/%d for updating '%s': %s. Retrying in %.1fs...",
                    attempt, max_retries, payload.get("itemName"), e, backoff_sec
                )
                time.sleep(backoff_sec)
                backoff_sec *= 2.0

        return False, f"Failed after {max_retries} attempts."

    def _get_json_with_retry(self, url: str, what: str, max_retries: int = 5) -> Tuple[bool, Any]:
        """GET ``url`` with jitter and exponential backoff on 429/5xx. Returns (ok, parsed_json)."""
        backoff_sec = 1.0
        for attempt in range(1, max_retries + 1):
            self._rate_limit()
            try:
                resp = self.session.get(url, timeout=30)
            except requests.RequestException as e:
                logger.warning("Network error fetching %s (attempt %d/%d): %s", what, attempt, max_retries, e)
                resp = None
            if resp is not None:
                if resp.status_code == 200:
                    try:
                        return True, resp.json()
                    except ValueError:
                        logger.warning("Non-JSON response fetching %s", what)
                        return False, None
                if resp.status_code == 401:
                    logger.error("Authentication failed (HTTP 401 Unauthorized). Your TP_AUTH_COOKIE has expired.")
                    return False, None
                if resp.status_code not in (429, 500, 502, 503, 504):
                    logger.warning("Failed to fetch %s (status %d): %s", what, resp.status_code, resp.text[:200])
                    return False, None
                logger.warning(
                    "HTTP %d fetching %s (attempt %d/%d). Backing off %.1fs...",
                    resp.status_code, what, attempt, max_retries, backoff_sec,
                )
            time.sleep(backoff_sec)
            backoff_sec *= 2.0
        return False, None

    def get_athlete_id(self) -> Tuple[bool, Optional[int]]:
        """Fetch the authenticated TrainingPeaks athlete/user ID (read-only)."""
        ok, data = self._get_json_with_retry(self.USER_INFO_URL, "user info")
        if not ok or not isinstance(data, dict):
            return False, None
        user_obj: Any = data.get("user") if isinstance(data.get("user"), dict) else data
        uid = user_obj.get("userId")
        if uid is None:
            return False, None
        return True, int(uid)

    def get_calendar_workouts(
        self,
        athlete_id: int,
        start_date: str,
        end_date: str,
    ) -> Tuple[bool, List[Dict[str, Any]]]:
        """Fetch workouts on the athlete's TrainingPeaks calendar between ``start_date`` and ``end_date`` (read-only)."""
        url = f"{self.CALENDAR_BASE_URL}/athletes/{int(athlete_id)}/workouts/{start_date}/{end_date}"
        ok, data = self._get_json_with_retry(url, "calendar workouts")
        if not ok:
            return False, []
        return True, data if isinstance(data, list) else []

    def schedule_workout(
        self,
        athlete_id: int,
        payload: Dict[str, Any],
        max_retries: int = 5,
    ) -> Tuple[bool, str]:
        """Schedule a planned workout onto the athlete's TrainingPeaks calendar."""
        url = f"{self.CALENDAR_BASE_URL}/athletes/{int(athlete_id)}/workouts"
        return self._calendar_write_with_retry("POST", url, payload, max_retries=max_retries)

    def update_calendar_workout(
        self,
        athlete_id: int,
        workout_id: int,
        payload: Dict[str, Any],
        max_retries: int = 5,
    ) -> Tuple[bool, str]:
        """Update an existing planned workout on the athlete's TrainingPeaks calendar."""
        url = f"{self.CALENDAR_BASE_URL}/athletes/{int(athlete_id)}/workouts/{int(workout_id)}"
        body = {**payload, "workoutId": int(workout_id)}
        return self._calendar_write_with_retry("PUT", url, body, max_retries=max_retries)

    def _calendar_write_with_retry(
        self,
        method: str,
        url: str,
        payload: Dict[str, Any],
        max_retries: int = 5,
    ) -> Tuple[bool, str]:
        """Execute a calendar POST or PUT with rate limiting and exponential backoff."""
        require_live_calendar_writes()
        backoff_sec = 1.0
        title = payload.get("title") or payload.get("workoutDay") or "workout"

        for attempt in range(1, max_retries + 1):
            self._rate_limit()
            try:
                resp = self.session.request(method, url, json=payload, timeout=30)
                if resp.status_code in (200, 201, 204):
                    try:
                        body = resp.json() if resp.content else {}
                    except ValueError:
                        body = {}
                    wkt_id = (body if isinstance(body, dict) else {}).get("workoutId", payload.get("workoutId", "N/A"))
                    action = "Updated" if method == "PUT" else "Scheduled"
                    return True, f"{action} (workoutId: {wkt_id})"
                if resp.status_code in (429, 500, 502, 503, 504):
                    logger.warning(
                        "HTTP %d on attempt %d/%d %s '%s'. Backing off %.1fs...",
                        resp.status_code, attempt, max_retries, method, title, backoff_sec,
                    )
                    time.sleep(backoff_sec)
                    backoff_sec *= 2.0
                    continue
                return False, f"HTTP {resp.status_code}: {resp.text[:300]}"
            except requests.RequestException as e:
                logger.warning(
                    "Network error on attempt %d/%d %s '%s': %s. Retrying in %.1fs...",
                    attempt, max_retries, method, title, e, backoff_sec,
                )
                time.sleep(backoff_sec)
                backoff_sec *= 2.0

        return False, f"Failed after {max_retries} attempts."


