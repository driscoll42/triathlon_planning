"""Stage and verify coach handoffs entirely against an in-memory calendar."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from threading import RLock


class HandoffError(RuntimeError):
    """The approved handoff could not be verified."""


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _payload(value: dict | None) -> dict | None:
    """Normalize TP's structured JSON representation while preserving step order."""
    if value is None:
        return None
    value = deepcopy(value)
    if isinstance(value.get("structure"), str):
        value["structure"] = json.loads(value["structure"])
    return value


def _instant(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Handoff times require an explicit UTC offset")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class StagedHandoff:
    manifest: str

    @property
    def handoff_id(self) -> str:
        return sha256(self.manifest.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class HandoffApproval:
    handoff_id: str
    approved_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class HandoffResult:
    handoff_id: str
    remote_ids: dict[str, int | None]
    calendar_verified: bool = True
    device_delivery: str = "unverified"


class FakeCalendar:
    """Store fake readbacks and idempotency receipts, including failed-response writes."""

    def __init__(self, calendar_id: str = "offline"):
        self.calendar_id = calendar_id
        self._records: dict[str, dict] = {}
        self._receipts: dict[tuple[str, str], dict | None] = {}
        self._next_id = 1
        self._lock = RLock()
        self.fail_after_write_for: str | None = None
        self.write_count = 0

    def read(self, session_id: str) -> dict | None:
        with self._lock:
            return deepcopy(self._records.get(session_id))

    def simulate_remote_edit(self, session_id: str, payload: dict | None) -> None:
        with self._lock:
            if payload is None:
                self._records.pop(session_id, None)
            else:
                remote_id = payload.get("workoutId", self._next_id)
                self._records[session_id] = {**deepcopy(payload), "workoutId": remote_id}
                self._next_id = max(self._next_id, remote_id + 1)

    def _apply(self, key: tuple[str, str], payload: dict | None) -> dict | None:
        session_id = key[1]
        old = self._records.get(session_id)
        if payload is None:
            expected = None
        else:
            remote_id = old["workoutId"] if old else self._next_id
            expected = {**deepcopy(payload), "workoutId": remote_id}
        self._receipts[key] = expected
        if _json(_payload(old)) == _json(_payload(expected)):
            return deepcopy(expected)
        if expected is None:
            self._records.pop(session_id, None)
        else:
            self._records[session_id] = deepcopy(expected)
            self._next_id = max(self._next_id, expected["workoutId"] + 1)
        self.write_count += 1
        if self.fail_after_write_for == session_id:
            self.fail_after_write_for = None
            raise HandoffError(f"Fake response lost after writing {session_id}")
        return deepcopy(expected)


def stage_handoff(
    provider: FakeCalendar, *, plan_revision: str, preview_id: str, control_state: dict,
    changes: dict[str, dict | None],
) -> StagedHandoff:
    """Capture the exact approved preview payloads and current remote baselines."""
    _check_control(plan_revision, control_state)
    if not plan_revision or not preview_id or not changes:
        raise ValueError("Staging requires a plan revision, preview ID, and changes")
    operations = {}
    with provider._lock:
        for session_id, change in sorted(changes.items()):
            if not session_id:
                raise ValueError("Calendar changes require immutable planned session IDs")
            baseline = _payload(provider.read(session_id))
            payload = _payload(change)
            if payload is not None:
                if not isinstance(payload.get("workoutDay"), str):
                    raise ValueError("Calendar payload requires its original local workoutDay")
                day = date.fromisoformat(payload["workoutDay"])
                if day.isoformat() != payload["workoutDay"]:
                    raise ValueError("Calendar workoutDay must be YYYY-MM-DD")
                if "workoutId" in payload:
                    remote_id = payload.pop("workoutId")
                    if baseline is None or baseline["workoutId"] != remote_id:
                        raise HandoffError(f"Staged remote ID differs for {session_id}")
            operations[session_id] = {"baseline": baseline, "payload": payload}
    return StagedHandoff(_json({
        "schema_version": 1, "calendar_id": provider.calendar_id, "plan_revision": plan_revision,
        "preview_id": preview_id, "control_state": control_state, "operations": operations,
    }))


def approve_handoff(
    staged: StagedHandoff, *, approved_at: datetime, expires_at: datetime,
) -> HandoffApproval:
    approved_at = _instant(approved_at)
    expires_at = _instant(expires_at)
    if expires_at <= approved_at:
        raise ValueError("Approval must expire after it is issued")
    return HandoffApproval(staged.handoff_id, approved_at, expires_at)


def _check_control(plan_revision: str, state: dict) -> None:
    if state.get("active_revision") != plan_revision:
        raise HandoffError("Selected plan revision changed")
    if state.get("paused") or state.get("needs_review"):
        raise HandoffError("Calendar handoff is paused pending review")


def apply_handoff(
    staged: StagedHandoff, approval: HandoffApproval, provider: FakeCalendar, *,
    as_of: datetime, plan_revision: str, preview_id: str, control_state: dict,
) -> HandoffResult:
    """Require the same plan, exact approval, and conditional fake writes on every retry."""
    manifest = json.loads(staged.manifest)
    _check_control(plan_revision, control_state)
    if approval.handoff_id != staged.handoff_id or not approval.approved_at <= _instant(as_of) < approval.expires_at:
        raise HandoffError("Missing or expired approval for this handoff")
    if (
        manifest["plan_revision"] != plan_revision or manifest["preview_id"] != preview_id
        or _json(manifest["control_state"]) != _json(control_state)
        or manifest["calendar_id"] != provider.calendar_id
    ):
        raise HandoffError("Approved handoff inputs changed")
    operations = manifest["operations"]
    ids = {}
    with provider._lock:
        for session_id, change in operations.items():
            key = (staged.handoff_id, session_id)
            expected = provider._receipts.get(key, change["baseline"])
            if _json(_payload(provider.read(session_id))) != _json(_payload(expected)):
                raise HandoffError(f"Remote calendar changed for {session_id}")
        for session_id, change in operations.items():
            key = (staged.handoff_id, session_id)
            expected = provider._receipts[key] if key in provider._receipts else provider._apply(key, change["payload"])
            observed = _payload(provider.read(session_id))
            if _json(observed) != _json(_payload(expected)):
                raise HandoffError(f"Calendar readback differs for {session_id}")
            ids[session_id] = observed["workoutId"] if observed is not None else None
    return HandoffResult(staged.handoff_id, ids)
