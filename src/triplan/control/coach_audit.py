"""Offline inventory of cached and timestamped coach evidence."""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
from zoneinfo import ZoneInfo

import highspy

from triplan.control.actuals import ActualsStore
from triplan.io.fit_ingest import deduplicate_activities, parse_fit_file
from triplan.paths import CONFIG_DIR, DATA_DIR, REPO_ROOT, TRAINING_PLANS_DIR
from triplan.solver.engine.config import EngineOptions
from triplan.solver.highs_runtime import DEFAULT_THREADS

SCHEMA_VERSION = 1
DEFAULT_ZONE = "America/Chicago"
WELLNESS = {
    "wellness_hrv": ("hrv_summaries.json", "hrvSummaries", ("lastNightAvg",)),
    "wellness_rhr": ("daily_summaries.json", "data", ("heartRate", "restingValue")),
    "wellness_sleep": ("sleep_summaries.json", "sleepSummaries", ("sleepScores", "overall", "value")),
}
UNITS = {
    "duration_min": "minutes", "tss": "TSS points", "mechanical_strain": "SPEC.md strain units",
    "avg_power": "watts", "avg_hr": "beats per minute", "wellness_hrv": "milliseconds",
    "wellness_rhr": "beats per minute", "wellness_sleep": "score points", "working_sets": "sets",
}


def utc_instant(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("Replay instants require a UTC offset")
    return instant.astimezone(timezone.utc)


def snapshot(records, as_of):
    """Select observations and revisions knowable by a specific instant."""
    cutoff = utc_instant(as_of)
    return [
        record for record in records
        if record["available_at"] is not None
        and utc_instant(record["available_at"]) <= cutoff
        and (record["observed_at"] is None or utc_instant(record["observed_at"]) <= cutoff)
    ]


def _relative(path):
    return path.relative_to(REPO_ROOT).as_posix()


def _source(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(2**20), b""):
            digest.update(block)
    return {"path": _relative(path), "sha256": digest.hexdigest()}


def _record(kind, source, zone, day=None, sport=None, observed_at=None, available_at=None, **values):
    return {
        "kind": kind, "source": source, "date": day, "sport": sport,
        "timezone": zone, "observed_at": observed_at, "available_at": available_at,
        "evidence": "as_of" if available_at is not None else "reconstructed",
        **values,
    }


def _fit_records(paths, digests, zone, workers):
    representatives = {}
    for path in paths:
        representatives[digests[path]] = path
    distinct = list(representatives.values())
    if workers == 1:
        parsed = list(map(parse_fit_file, distinct))
    else:
        with ProcessPoolExecutor(max_workers=workers) as executor:
            parsed = list(executor.map(parse_fit_file, distinct, chunksize=8))
    _, dropped = deduplicate_activities(parsed)
    duplicates = {row.file_path for row, _, _ in dropped}
    by_path = {a.file_path: a for a in parsed}
    iana_zone = ZoneInfo(zone)
    for path in paths:
        representative = representatives[digests[path]]
        activity = by_path[representative]
        if path != representative:
            activity = replace(activity, file_path=path)
        instant = activity.start_time
        if instant is not None and instant.tzinfo is None:
            # FIT timestamp, unlike local_timestamp, represents UTC.
            instant = instant.replace(tzinfo=timezone.utc)
        day = instant.astimezone(iana_zone).date().isoformat() if instant else None
        provenance = None
        if activity.has_stryd_power:
            provenance = "stryd"
        elif activity.sport == "Bike" and activity.sub_sport == "indoor_cycling":
            provenance = "indoor_cycling"
        yield _record(
            "fit", _relative(activity.file_path), zone, day, activity.sport,
            observed_at=instant.astimezone(timezone.utc).isoformat() if instant else None,
            device_name=activity.device_name, device_provenance=provenance,
            has_stryd_power=activity.has_stryd_power, sub_sport=activity.sub_sport,
            avg_power=activity.avg_power, avg_hr=activity.avg_hr,
            duration_min=activity.duration_sec / 60, tss=activity.tss,
            mechanical_strain=activity.mechanical_strain,
            duplicate=path != representative or path in duplicates,
            parse_error=activity.parse_error is not None,
            activity_record=activity.ok and activity.duration_sec > 0,
        )


def _wellness_records(path, kind, collection, keys, zone):
    source = _relative(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get(collection, []) if isinstance(payload, dict) else payload
    for row in rows:
        value = row
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        day = row.get("calendarDate")
        if day:
            yield _record(kind, source, zone, day, value=value)


def _legacy_plans(path, zone):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        counts = Counter(
            (row.get("Sport") or row.get("sport"), row.get("Date") or row.get("date"),
             row.get("Week") or row.get("week"), row.get("Day") or row.get("day"))
            for row in csv.DictReader(stream)
        )
    for (sport, day, week, weekday), count in counts.items():
        yield _record("plan_export", _relative(path), zone, day, sport,
                      relative_week=week, weekday=weekday, sessions=count)


def _ledger_records(path, zone):
    from triplan.control.coach_ledger import CoachLedger

    source = _relative(path)
    for event in CoachLedger(path).export()["events"]:
        payload = event["payload"]
        kind = event["kind"]
        available = utc_instant(event["available_at"]).isoformat()
        if kind == "plan":
            for session in payload["sessions"]:
                yield _record(
                    kind, source, session.get("timezone") or zone, session["local_date"], session["sport"],
                    available_at=available, event_key=event["key"], values=session,
                    plan_id=payload["plan_id"], revision_id=payload["revision_id"],
                )
        else:
            activity = payload.get("activity", {})
            observed = payload.get("observed_at") or payload.get("start_at")
            yield _record(
                kind, source, payload.get("timezone") or zone, activity.get("date") or payload.get("local_date"),
                activity.get("sport"), observed_at=utc_instant(observed).isoformat() if observed else None,
                available_at=available, event_key=event["key"], values=payload,
            )


def _coverage(records):
    groups = defaultdict(list)
    for row in records:
        groups[(row["kind"], row["sport"] or "")].append(row)
    result = []
    for (kind, sport), rows in sorted(groups.items()):
        dates = {
            date.fromisoformat(r["date"]) for r in rows
            if r["date"] and r.get("activity_record", True) and not r.get("parse_error")
            and r.get("value", True) is not None
        }
        first, last = (min(dates), max(dates)) if dates else (None, None)
        gaps = []
        if first:
            gaps = [
                day.isoformat()
                for n in range((last - first).days + 1)
                if (day := first + timedelta(days=n)) not in dates
            ]
        repeated_days = sum(count - 1 for count in Counter(r["date"] for r in rows if r["date"]).values())
        result.append({
            "kind": kind, "sport": sport or None, "record_count": len(rows), "observed_days": len(dates),
            "first_day": first.isoformat() if first else None, "last_day": last.isoformat() if last else None,
            "missing_days": gaps, "repeated_dates": repeated_days,
            "duplicate_records": sum(bool(r.get("duplicate")) for r in rows),
            "parse_errors": sum(bool(r.get("parse_error")) for r in rows),
            "as_of_records": sum(r["available_at"] is not None for r in rows),
            "reconstructed_records": sum(r["available_at"] is None for r in rows),
        })
    return result


def _environment():
    config = EngineOptions()
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    return {
        "commit": commit, "python": sys.version.split()[0], "platform": platform.platform(),
        "processor": platform.processor(), "solver": highspy.Highs().version(), "threads": DEFAULT_THREADS,
        "mip_rel_gap": config.mip_rel_gap, "solver_timeout_s": None, "seed": 0,
    }


def build_manifest(zone=DEFAULT_ZONE, workers=1):
    """Inventory local inputs. Absence of a record does not certify rest."""
    from triplan.control.coach_cold_start import eligible_cutoffs
    from triplan.control.coach_research import eligibility

    ZoneInfo(zone)
    fit_roots = (DATA_DIR / "garmin" / "activities" / "fit_files", DATA_DIR / "fit_files")
    fit_paths = sorted({
        path.resolve() for directory in fit_roots for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() == ".fit"
    })
    sources = [_source(path) for path in fit_paths]
    digests = {path: source["sha256"] for path, source in zip(fit_paths, sources)}
    records = list(_fit_records(fit_paths, digests, zone, workers))
    wellness_dir = DATA_DIR / "garmin" / "wellness"
    for kind, (filename, collection, keys) in WELLNESS.items():
        path = wellness_dir / filename
        if path.is_file():
            sources.append(_source(path))
            records.extend(_wellness_records(path, kind, collection, keys, zone))
    lifting = DATA_DIR / "lifting" / "parsed_lifting_history.json"
    if lifting.is_file():
        sources.append(_source(lifting))
        records.extend(
            _record("lifting", _relative(lifting), zone, row["date"], "Strength",
                    working_sets=row.get("total_working_sets"))
            for row in json.loads(lifting.read_text(encoding="utf-8"))
        )
    for path in sorted(TRAINING_PLANS_DIR.glob("*daily*.csv")):
        sources.append(_source(path))
        records.extend(_legacy_plans(path, zone))
    actuals = DATA_DIR / "actuals.json"
    if actuals.is_file():
        sources.append(_source(actuals))
        records.extend(
            _record("actual", _relative(actuals), zone, row.date, row.sport, values=row.to_dict())
            for row in ActualsStore(actuals, auto_save=False).all()
        )
    ledger = DATA_DIR / "coach" / "ledger.sqlite3"
    if ledger.is_file():
        sources.append(_source(ledger))
        if (wal := ledger.with_name(f"{ledger.name}-wal")).is_file():
            sources.append(_source(wal))
        records.extend(_ledger_records(ledger, zone))
    for path in [CONFIG_DIR / "athlete_profile.yaml", DATA_DIR / "workout_library.csv"]:
        if path.is_file():
            sources.append(_source(path))
    load_path = DATA_DIR / "coach" / "daily_load.json"
    daily_load = []
    if load_path.is_file():
        sources.append(_source(load_path))
        daily_load = json.loads(load_path.read_text(encoding="utf-8"))
    cold_start_missing = [] if eligible_cutoffs(daily_load) else ["continuous certified daily run load and explicit rest"]
    return {
        "schema_version": SCHEMA_VERSION, "timezone": zone, "sources": sources, "units": UNITS,
        "environment": _environment(), "records": records, "coverage": _coverage(records), "daily_load": daily_load,
        "eligibility": {
            "EXP-011": {"eligible": not cold_start_missing, "missing": cold_start_missing},
            "EXP-012": {"eligible": True, "missing": []},
            **eligibility(records),
        },
    }
