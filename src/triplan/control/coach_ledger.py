"""Private, as-of evidence for coach reports. MPC continues to read ActualsStore."""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from triplan.control.actuals import ActualsStore, CompletedActivity
from triplan.paths import DATA_DIR

DEFAULT_LEDGER = DATA_DIR / "coach" / "ledger.sqlite3"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    available_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (kind, key, available_at)
)
"""
_SPORTS = {"cycling": "bike", "running": "run", "swimming": "swim", "lifting": "strength"}
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("Timestamps require an explicit UTC offset")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime | str) -> str:
    return _utc(value).isoformat(timespec="microseconds")


def _check_local(local_date: str, zone: str, instant: datetime | str | None = None) -> None:
    day = date.fromisoformat(local_date)
    iana_zone = ZoneInfo(zone)
    if instant is not None and _utc(instant).astimezone(iana_zone).date() != day:
        raise ValueError("Timestamp and IANA zone disagree with local training date")


def _sport(value: str) -> str:
    normalized = value.strip().lower()
    return _SPORTS.get(normalized, normalized)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False, default=_stamp)


def _identifier(value: object) -> str:
    return sha256(_json(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PlannedSession:
    session_id: str
    local_date: str
    sport: str
    code: str
    duration_min: float
    description: str = ""
    start_at: datetime | str | None = None
    timezone: str = "America/Chicago"
    brick_run_min: float = 0.0
    anchor: bool = False
    phase: str = ""
    race: bool = False
    purpose: str = ""
    selection_reason: str = ""
    constraints: str = ""

    def __post_init__(self) -> None:
        _check_local(self.local_date, self.timezone, self.start_at)
        if self.start_at is not None:
            object.__setattr__(self, "start_at", _utc(self.start_at))
        if not (math.isfinite(self.duration_min) and 0 <= self.brick_run_min <= self.duration_min):
            raise ValueError("Invalid duration or brick run minutes")


@dataclass(frozen=True)
class PlanRevision:
    plan_id: str
    revision_id: str
    available_at: datetime
    sessions: tuple[PlannedSession, ...]


@dataclass(frozen=True)
class CheckIn:
    local_date: str
    timezone: str
    available_at: datetime
    stress: int | None = None
    sleep_context: str | None = None
    illness: bool | None = None
    pain_site: str | None = None
    pain_severity: int | None = None
    stiffness_change: str | None = None
    observed_at: datetime | str | None = None

    @property
    def requires_review(self) -> bool:
        return bool(
            self.illness or (self.pain_site or "").strip() or self.pain_severity
            or (self.stiffness_change or "").strip().lower() in {"worse", "worsening", "increased"}
        )


@dataclass(frozen=True)
class SessionOutcome:
    session_id: str
    local_date: str
    timezone: str
    available_at: datetime
    effort: float | None = None
    completion_reason: str | None = None
    override: str | None = None
    status: str | None = None
    observed_at: datetime | str | None = None


@dataclass(frozen=True)
class ReconciliationRow:
    session: PlannedSession | None
    activities: tuple[CompletedActivity, ...]
    status: str
    review_reason: str | None = None
    activity_available_at: tuple[str, ...] = ()
    outcome: SessionOutcome | None = None
    activity_start_at: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class _Actual:
    activity: CompletedActivity
    timezone: str
    available_at: str
    start_at: str | None = None
    session_id: str | None = None


def read_plan_csv(
    path: Path, *, plan_id: str, available_at: datetime, timezone: str,
    first_date: date | str | None = None,
) -> PlanRevision:
    """Read a dated CSV or a Week/Day export anchored to its first Monday."""
    first = date.fromisoformat(first_date) if isinstance(first_date, str) else first_date
    sessions = []
    occurrences = Counter()
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        for raw in csv.DictReader(source):
            row = {key.strip().lower(): (value or "").strip() for key, value in raw.items()}
            local_date = row.get("local_date") or row.get("date")
            if not local_date:
                if first is None or first.weekday() != 0:
                    raise ValueError("A Week/Day plan requires its Monday start date")
                week = int(row["week"])
                if week < 1:
                    raise ValueError("Plan week must begin at 1")
                day = _DAYS.index(row["day"][:3].lower())
                local_date = (first + timedelta(weeks=week - 1, days=day)).isoformat()
            code = row.get("code") or row.get("workout_code")
            if not code:
                raise ValueError("Plan rows require a workout code")
            sport = "rest" if code.upper() == "REST" else _sport(row["sport"])
            signature = (plan_id, local_date, sport, code)
            occurrences[signature] += 1
            session_id = row.get("session_id") or _identifier((signature, occurrences[signature]))
            sessions.append(PlannedSession(
                session_id, local_date, sport, code,
                float(row.get("duration_min") or row.get("duration") or 0),
                row.get("description", ""), row.get("start_at") or None,
                row.get("timezone") or timezone, float(row.get("brick_run_min") or 0),
                row.get("anchor", "").lower() in {"yes", "true", "1"},
                row.get("phase", ""), row.get("race", "").lower() in {"yes", "true", "1"},
                row.get("purpose", ""), row.get("selection_reason", ""), row.get("constraints", ""),
            ))
    sessions.sort(key=lambda item: (item.local_date, item.start_at is None, item.start_at, item.session_id))
    revision_id = _identifier([asdict(session) for session in sessions])
    return PlanRevision(plan_id, revision_id, _utc(available_at), tuple(sessions))


class CoachLedger:
    """Append-only revisions with explicit privacy deletion of athlete feedback."""

    def __init__(self, path: Path = DEFAULT_LEDGER):
        self.path = Path(path)

    def _events(self, as_of: datetime | None = None, *, include_history=False) -> list[dict]:
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'").fetchone():
                return []
            return self._query(db, as_of, include_history=include_history)

    @staticmethod
    def _query(db: sqlite3.Connection, as_of: datetime | None, *, include_history=False) -> list[dict]:
        sql = "SELECT * FROM events"
        order = " ORDER BY available_at, kind, key"
        sql += " WHERE 1" if include_history else " WHERE kind NOT IN ('history','sync')"
        if as_of is not None:
            sql += " AND available_at <= ?"
        rows = db.execute(sql + order, () if as_of is None else (_stamp(as_of),))
        return [
            {"kind": kind, "key": key, "available_at": available, "payload": json.loads(payload)}
            for kind, key, available, payload in rows
        ]

    def _record(self, records: list[tuple[str, str, datetime, dict]], *, legacy_import: bool = False) -> None:
        if not records:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(_SCHEMA)
            for kind, key, available_at, payload in records:
                available = _stamp(available_at)
                encoded = _json(payload)
                if kind == "plan":
                    previous_revision = db.execute(
                        "SELECT payload FROM events WHERE kind = 'plan' AND key = ? "
                        "AND json_extract(payload, '$.revision_id') = ? LIMIT 1",
                        (key, payload["revision_id"]),
                    ).fetchone()
                    if previous_revision and previous_revision[0] != encoded:
                        raise ValueError("A plan revision ID cannot describe different sessions")
                previous = db.execute(
                    "SELECT available_at, payload FROM events WHERE kind = ? AND key = ? "
                    "AND available_at <= ? ORDER BY available_at DESC LIMIT 1",
                    (kind, key, available),
                ).fetchone()
                if previous:
                    if legacy_import:
                        prior = json.loads(previous[1])
                        payload["session_id"] = prior["session_id"]
                        if payload["activity"]["date"] == prior["activity"]["date"]:
                            payload["start_at"] = prior["start_at"]
                            payload["timezone"] = prior["timezone"]
                        encoded = _json(payload)
                    if previous[1] == encoded:
                        continue
                    if previous[0] == available:
                        raise ValueError(f"Conflicting revisions for {kind} {key} at {available}")
                db.execute("INSERT INTO events VALUES (?, ?, ?, ?)", (kind, key, available, encoded))

    def record_plan(self, plan: PlanRevision) -> None:
        ids = [session.session_id for session in plan.sessions]
        if not plan.plan_id or not plan.revision_id or any(not item for item in ids) or len(set(ids)) != len(ids):
            raise ValueError("Plan, revision and unique session IDs are required")
        self._record([("plan", plan.plan_id, plan.available_at, {
            "plan_id": plan.plan_id, "revision_id": plan.revision_id,
            "sessions": [asdict(session) for session in plan.sessions],
        })])

    def import_plan_csv(self, path: Path, **kwargs) -> PlanRevision:
        plan = read_plan_csv(path, **kwargs)
        self.record_plan(plan)
        return plan

    def get_plan(self, as_of: datetime, plan_id: str | None = None) -> PlanRevision | None:
        events = self._events(as_of)
        if plan_id is not None:
            return self._plan(events, plan_id)
        state = self._control_state(events, as_of)
        return self._plan(events, revision_id=state["active_revision"])

    @staticmethod
    def _plan(
        events: list[dict], plan_id: str | None = None, revision_id: str | None = None,
    ) -> PlanRevision | None:
        for event in reversed(events):
            if event["kind"] != "plan" or (plan_id is not None and plan_id != event["key"]):
                continue
            payload = event["payload"]
            if revision_id is not None and revision_id != payload["revision_id"]:
                continue
            return PlanRevision(
                payload["plan_id"], payload["revision_id"], _utc(event["available_at"]),
                tuple(PlannedSession(**session) for session in payload["sessions"]),
            )
        return None

    def record_actual(
        self, activity: CompletedActivity, *, available_at: datetime, timezone: str,
        start_at: datetime | str | None = None, session_id: str | None = None,
    ) -> None:
        _check_local(activity.date, timezone, start_at)
        if start_at is not None and _utc(start_at) > _utc(available_at):
            raise ValueError("Activity start cannot follow availability")
        self._record([("actual", activity.activity_id, available_at, {
            "activity": activity.to_dict(), "timezone": timezone,
            "start_at": _stamp(start_at) if start_at is not None else None, "session_id": session_id,
        })])

    def import_actuals(self, store: ActualsStore, *, available_at: datetime, timezone: str) -> None:
        records = []
        for activity in store.all():
            _check_local(activity.date, timezone)
            records.append(("actual", activity.activity_id, available_at, {
                "activity": activity.to_dict(), "timezone": timezone, "start_at": None, "session_id": None,
            }))
        self._record(records, legacy_import=True)

    def record_check_in(self, item: CheckIn) -> None:
        if item.stress is not None and not 1 <= item.stress <= 5:
            raise ValueError("Stress must be between 1 and 5")
        if item.pain_severity is not None and not 0 <= item.pain_severity <= 10:
            raise ValueError("Pain severity must be between 0 and 10")
        self._feedback("check_in", item.local_date, item)

    def record_test(self, sport, position, protocol, day, zone, available_at):
        """Record the date of a manually verified test without changing CP."""
        if sport not in {"bike", "run"} or position not in (
            {"aero", "upright"} if sport == "bike" else {"running"}
        ):
            raise ValueError("Specify aero or upright for bike, running for run")
        if protocol != "two-point" and not (sport == "bike" and protocol == "mlss"):
            raise ValueError("Expected two-point or cycling MLSS")
        if day > available_at.astimezone(ZoneInfo(zone)).date():
            raise ValueError("Future test date")
        self._record([("test_date", f"{sport}/{position}/{day}", available_at, {
            "date": day.isoformat(), "sport": sport, "position": position,
            "protocol": protocol, "timezone": zone,
        })])

    def record_outcome(self, item: SessionOutcome) -> None:
        if item.effort is not None and not 0 <= item.effort <= 10:
            raise ValueError("Effort must be between 0 and 10")
        if item.status not in (None, "completed", "shortened", "confirmed_missed"):
            raise ValueError("Unknown outcome status")
        events = self._events(item.available_at)
        if not any(
            session["session_id"] == item.session_id and session["local_date"] == item.local_date
            for event in events if event["kind"] == "plan" for session in event["payload"]["sessions"]
        ):
            raise ValueError("Outcome requires a recorded planned session on the training date")
        self._feedback("outcome", item.session_id, item)

    def _feedback(self, kind: str, key: str, item: CheckIn | SessionOutcome) -> None:
        _check_local(item.local_date, item.timezone, item.observed_at)
        if item.observed_at is not None and _utc(item.observed_at) > _utc(item.available_at):
            raise ValueError("Observation cannot follow availability")
        payload = asdict(item)
        payload.pop("available_at")
        if item.observed_at is not None:
            payload["observed_at"] = _stamp(item.observed_at)
        self._record([(kind, key, item.available_at, payload)])

    def check_in(self, local_date: str, as_of: datetime) -> CheckIn | None:
        for event in reversed(self._events(as_of)):
            if event["kind"] == "check_in" and event["key"] == local_date:
                return CheckIn(**event["payload"], available_at=_utc(event["available_at"]))
        return None

    def _delete(self, kind: str, key: str) -> int:
        if not self.path.exists():
            return 0
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA secure_delete = ON")
            return db.execute("DELETE FROM events WHERE kind = ? AND key = ?", (kind, key)).rowcount

    def delete_check_in(self, local_date: str) -> int:
        return self._delete("check_in", local_date)

    def delete_outcome(self, session_id: str) -> int:
        return self._delete("outcome", session_id)

    def export(self) -> dict:
        return {"schema_version": 1, "events": self._events(include_history=True)}

    def record_control(
        self, action: str, *, available_at: datetime, reason: str,
        until: datetime | str | None = None, revision_id: str | None = None,
    ) -> None:
        if action not in {"pause", "break", "review", "resume", "switch", "reject", "undo"}:
            raise ValueError("Unknown coach control action")
        if not reason.strip():
            raise ValueError("Control actions require a reason")
        stamp = _stamp(available_at)
        end = _stamp(until) if until is not None else None
        if end is not None and (action != "pause" or end <= stamp):
            raise ValueError("Only a pause can have a future end")
        payload = {"action": action, "reason": reason.strip(), "until": end, "revision_id": revision_id}
        encoded = _json(payload)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(_SCHEMA)
            existing = db.execute(
                "SELECT payload FROM events WHERE kind = 'control' AND key = 'coach' AND available_at = ?",
                (stamp,),
            ).fetchone()
            if existing is not None and existing[0] == encoded:
                return
            latest = db.execute("SELECT MAX(available_at) FROM events WHERE kind = 'control'").fetchone()[0]
            if latest is not None and latest >= stamp:
                raise ValueError("Control actions must follow the last action")
            events = self._query(db, available_at)
            state = self._control_state(events, available_at)
            if action in {"review", "resume"} and (not revision_id or revision_id != state["active_revision"]):
                raise ValueError("Review and resume require the current plan revision")
            if action == "resume" and (state["needs_review"] or state["reviewed_revision"] != revision_id):
                raise ValueError("Resume requires a fresh review")
            if action == "switch" and (not revision_id or self._plan(events, revision_id=revision_id) is None):
                raise ValueError("Switch requires a recorded plan revision")
            if action == "undo" and not any(
                event["payload"]["action"] not in {"review", "undo"} for event in self._controls(events)
            ):
                raise ValueError("There is no decision to undo")
            db.execute("INSERT INTO events VALUES ('control', 'coach', ?, ?)", (stamp, encoded))

    @staticmethod
    def _controls(events: list[dict]) -> list[dict]:
        decisions = []
        for event in events:
            if event["kind"] != "control":
                continue
            if event["payload"]["action"] == "undo":
                # Undo makes the preceding decision ineffective and invalidates its review trail.
                while decisions and decisions[-1]["payload"]["action"] in {"review", "undo"}:
                    decisions.pop()
                if decisions:
                    decisions.pop()
            decisions.append(event)
        return decisions

    @classmethod
    def _control_state(cls, events: list[dict], as_of: datetime) -> dict:
        active = cls._plan(events)
        pinned = None
        reviewed = None
        reviewed_at = None
        needs_review = False
        paused = False
        until = None
        reason = None
        control_available_at = None
        for event in cls._controls(events):
            payload = event["payload"]
            action = payload["action"]
            reason = payload["reason"]
            control_available_at = event["available_at"]
            if action in {"pause", "break"}:
                paused, until = True, payload["until"]
            if action == "switch":
                pinned = payload["revision_id"]
            if action in {"pause", "break", "switch", "undo"}:
                reviewed, needs_review = None, True
                reviewed_at = None
            elif action == "review":
                reviewed, needs_review = payload["revision_id"], False
                reviewed_at = event["available_at"]
            elif action == "resume":
                paused, until = False, None
                reviewed = None
        current = pinned or (active.revision_id if active else None)
        if reviewed is not None and reviewed != current:
            needs_review = True
        if until is not None and until <= _stamp(as_of):
            paused = False
            if reviewed_at is None or reviewed_at < until:
                needs_review = True
        return {
            "active_revision": current, "paused": paused, "needs_review": needs_review,
            "until": until, "reason": reason, "reviewed_revision": reviewed,
            "control_available_at": control_available_at,
        }

    def control_state(self, as_of: datetime) -> dict:
        return self._control_state(self._events(as_of), as_of)

    def reconcile(self, as_of: datetime, plan: PlanRevision | None = None) -> tuple[ReconciliationRow, ...]:
        events = self._events(as_of)
        plan = plan or self._plan(events, revision_id=self._control_state(events, as_of)["active_revision"])
        if plan is not None and _utc(plan.available_at) > _utc(as_of):
            raise ValueError("Plan was unavailable at reconciliation time")
        actuals = {}
        outcomes = {}
        for event in events:
            payload = event["payload"]
            if event["kind"] == "actual":
                actuals[event["key"]] = _Actual(
                    CompletedActivity.from_dict(payload["activity"]), payload["timezone"],
                    event["available_at"], payload["start_at"], payload["session_id"],
                )
            elif event["kind"] == "outcome":
                outcomes[event["key"]] = SessionOutcome(**payload, available_at=_utc(event["available_at"]))
        from triplan.control.coach_history import history_records
        for row in history_records(self, as_of, kinds={"fit"}):
            activity = CompletedActivity.from_dict(row["activity"])
            actuals.setdefault(activity.activity_id, _Actual(
                activity, row["timezone"], row["available_at"], row["observed_at"], None,
            ))
        return _reconcile(plan.sessions if plan else (), actuals.values(), outcomes, _utc(as_of))


def _legs(sport: str, duration: float, brick_run: float) -> dict[str, float]:
    sport = _sport(sport)
    if sport == "brick" or (sport == "bike" and brick_run > 0):
        return {"bike": max(0.0, duration - brick_run), "run": brick_run}
    return {sport: duration}


def _candidate(session: PlannedSession, actual: _Actual) -> bool:
    if session.local_date != actual.activity.date or session.code.upper() == "REST":
        return False
    expected = _legs(session.sport, session.duration_min, session.brick_run_min)
    executed = _legs(actual.activity.sport, actual.activity.duration_min, actual.activity.brick_run_min)
    if not executed.keys() <= expected.keys():
        return False
    if session.start_at is None or actual.start_at is None:
        return True
    target = session.start_at
    if expected.keys() == {"bike", "run"} and executed.keys() == {"run"}:
        target += timedelta(minutes=expected["bike"])
    return abs(_utc(actual.start_at) - target) <= timedelta(hours=2)


def _overlapping_rides(actuals: list[_Actual]) -> set[str]:
    """Hold overlapping rides for review when the normalized ledger has no device priority."""
    rides = sorted(
        (item for item in actuals if item.start_at and _sport(item.activity.sport) == "bike"),
        key=lambda item: item.start_at,
    )
    duplicates = set()
    for index, first in enumerate(rides):
        start = _utc(first.start_at)
        end = start + timedelta(minutes=first.activity.duration_min)
        for second in rides[index + 1:]:
            later = _utc(second.start_at)
            if later >= end or later - start > timedelta(seconds=300):
                break
            duplicates.update((first.activity.activity_id, second.activity.activity_id))
    return duplicates


def _row(
    session: PlannedSession | None, actuals: list[_Actual], status: str,
    reason: str | None = None, outcome: SessionOutcome | None = None,
) -> ReconciliationRow:
    return ReconciliationRow(
        session, tuple(item.activity for item in actuals), status, reason,
        tuple(item.available_at for item in actuals), outcome, tuple(item.start_at for item in actuals),
    )


def _reconcile(sessions, actuals, outcomes, as_of: datetime) -> tuple[ReconciliationRow, ...]:
    actuals = sorted(
        (item for item in actuals if date.fromisoformat(item.activity.date)
         <= as_of.astimezone(ZoneInfo(item.timezone)).date()),
        key=lambda item: (item.activity.date, item.activity.activity_id),
    )
    planned = {session.session_id: session for session in sessions}
    planned_legs = {
        id_: _legs(session.sport, session.duration_min, session.brick_run_min)
        for id_, session in planned.items()
    }
    assigned = defaultdict(list)
    reviews = {}
    leftovers = []
    inferred = []
    occupied = defaultdict(set)
    duplicates = _overlapping_rides(actuals)
    for item in actuals:
        activity = item.activity
        id_ = item.session_id
        duplicate = activity.activity_id in duplicates
        if duplicate:
            reason = "possible_duplicate_ride"
            for candidate_id, session in planned.items():
                if id_ == candidate_id or (id_ is None and _candidate(session, item)):
                    reviews[candidate_id] = reason
            leftovers.append(_row(None, [item], "unknown", reason))
        elif id_ is None:
            inferred.append(item)
        elif id_ not in planned:
            leftovers.append(_row(None, [item], "unknown", "explicit_session_absent"))
        else:
            legs = _legs(activity.sport, activity.duration_min, activity.brick_run_min)
            if (planned[id_].code.upper() == "REST" or not legs.keys() <= planned_legs[id_].keys()
                    or occupied[id_] & legs.keys()):
                reviews[id_] = "conflicting_explicit_link"
            assigned[id_].append(item)
            occupied[id_].update(legs)

    proposals = []
    contenders = Counter()
    for item in inferred:
        activity = item.activity
        legs = _legs(activity.sport, activity.duration_min, activity.brick_run_min)
        matching = [
            id_ for id_, session in planned.items()
            if not (occupied[id_] & legs.keys()) and _candidate(session, item)
        ]
        proposals.append((item, legs, matching))
        contenders.update((id_, sport) for id_ in matching for sport in legs)
    for item, legs, matching in proposals:
        if not matching:
            leftovers.append(_row(None, [item], "unplanned"))
        elif len(matching) == 1 and all(contenders[matching[0], sport] == 1 for sport in legs):
            assigned[matching[0]].append(item)
        else:
            for id_ in matching:
                reviews[id_] = "ambiguous_match"
            leftovers.append(_row(None, [item], "unknown", "ambiguous_match"))

    rows = []
    for id_, session in planned.items():
        outcome = outcomes.get(id_)
        if outcome and outcome.local_date != session.local_date:
            outcome = None
        matched = assigned[id_]
        reason = reviews.get(id_)
        outcome_status = outcome.status if outcome else None
        if outcome_status == "confirmed_missed" and matched:
            reason = "outcome_conflicts_with_activity"
        if reason:
            status = "unknown"
        elif session.code.upper() == "REST" or _sport(session.sport) == "rest":
            status = "rest"
        elif outcome_status:
            status = outcome_status
        elif matched:
            executed = {}
            for item in matched:
                act = item.activity
                executed.update(_legs(act.sport, act.duration_min, act.brick_run_min))
            if not planned_legs[id_].keys() <= executed.keys():
                status, reason = "unknown", "brick_leg_missing"
            else:
                shortened = any(
                    executed[sport] + 1 < minutes for sport, minutes in planned_legs[id_].items()
                )
                status = "shortened" if shortened else "completed"
        else:
            status = "unknown"
        rows.append(_row(session, matched, status, reason, outcome))
    return tuple(rows + leftovers)
