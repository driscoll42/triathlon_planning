"""Local cache imports for the private coach. No remote calls or inferred rest."""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
import time
from zoneinfo import ZoneInfo

from triplan.control.actuals import CompletedActivity
from triplan.control.coach_audit import WELLNESS
from triplan.control.coach_ledger import CoachLedger, _stamp, _utc
from triplan.io.fit_ingest import ParsedActivity, deduplicate_activities, parse_fit_file
from triplan.io.garmin_wellness import wellness_from_maps
from triplan.paths import DATA_DIR

SOURCES = ("fit", "lifting", *WELLNESS)


def _latest(ledger, as_of):
    events = ledger._events(as_of, include_history=True)
    rows, sync = {}, {}
    for event in events:
        if event["kind"] == "history":
            rows[event["key"]] = event
        elif event["kind"] == "sync":
            sync = event
    return rows, sync


def history_records(ledger, as_of, kinds=None):
    """Return the latest nonduplicate versions available at this decision."""
    rows, _ = _latest(ledger, as_of)
    return [
        dict(event["payload"], available_at=event["available_at"])
        for event in rows.values()
        if not event["payload"].get("duplicate")
        and (kinds is None or event["payload"]["kind"] in kinds)
    ]


def wellness_snapshot(ledger, as_of, zone):
    series = {kind: {} for kind in WELLNESS}
    for row in history_records(ledger, as_of, kinds=WELLNESS):
        series[row["kind"]][row["date"]] = row["value"]
    if any(series.values()):
        return wellness_from_maps(as_of.astimezone(ZoneInfo(zone)).date().isoformat(),
                                  series["wellness_hrv"], series["wellness_rhr"], series["wellness_sleep"])
    return None


def _status(payload, last_success, as_of):
    sources = {}
    for kind in SOURCES:
        item = payload.get("sources", {}).get(kind, {})
        latest = item.get("last_day")
        age = (as_of.date() - date.fromisoformat(latest)).days if latest else None
        sources[kind] = dict(item, age_days=age, stale=not item.get("present") or age is None or age > 2)
    return {"last_success": last_success, "sources": sources,
            "stale_sync": not last_success or _utc(as_of) - _utc(last_success) > timedelta(days=2)}


def history_status(ledger, as_of):
    _, sync = _latest(ledger, as_of)
    payload = sync.get("payload", {})
    return _status(payload, sync.get("available_at"), as_of.astimezone(ZoneInfo(payload.get("timezone", "UTC"))))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _daily(path, kind, root, zone, today, stats):
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    lifting = kind == "lifting"
    if not lifting and isinstance(raw, dict):
        raw = raw.get(WELLNESS[kind][1])
    if not isinstance(raw, list):
        raise ValueError(f"Expected an array of {kind} observations")
    accepted, conflicts = {}, set()
    for row in raw:
        try:
            day = date.fromisoformat(row["date" if lifting else "calendarDate"])
            if day > today:
                raise ValueError
            if lifting:
                value = row["total_working_sets"]
                exercises = row.get("exercises", [])
                if not _number(value) or value < 0 or not isinstance(exercises, list):
                    raise ValueError
                for lift in exercises:
                    if not isinstance(lift, dict) or any(
                        lift.get(field) is not None and not isinstance(lift[field], str)
                        for field in ("exercise", "equipment")
                    ):
                        raise ValueError
                    if lift.get("best_e1rm_lbs") is not None and not _number(lift["best_e1rm_lbs"]):
                        raise ValueError
                fields = dict(sport="Strength", working_sets=value, exercises=exercises)
            else:
                value = row
                for key in WELLNESS[kind][2]:
                    value = value[key]
                if not _number(value) or value < 0 or (value == 0 and kind != "wellness_sleep"):
                    raise ValueError
                if kind == "wellness_sleep" and value > 100:
                    raise ValueError
                fields = dict(sport=None, value=value)
            record = dict(kind=kind, source=path.relative_to(root).as_posix(), timezone=zone.key,
                          observed_at=None, date=day.isoformat(), evidence="reconstructed", **fields)
            json.dumps(record, allow_nan=False)
        except (ValueError, TypeError, KeyError):
            stats["excluded"] += 1
            continue
        key = f"{kind}/{day}"
        if key in accepted:
            if accepted[key] == record:
                stats["duplicates"] += 1
            else:
                conflicts.add(key)
        else:
            accepted[key] = record
    stats["conflicts"] += len(conflicts)
    return {key: row for key, row in accepted.items() if key not in conflicts}


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _fit(path, parsed, digest, root, zone, now):
    if _digest(path) != digest:
        raise ValueError("FIT changed during import. Retry after the cache finishes updating.")
    if not parsed.ok or not parsed.start_time or not 0 < parsed.duration_sec < math.inf:
        return None
    start = parsed.start_time
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if start > now:
        return None
    activity = CompletedActivity.from_parsed_activity(parsed, activity_id=digest)
    activity.date = start.astimezone(zone).date().isoformat()
    activity.source = "fit_reconstructed"
    return dict(kind="fit", source=path.relative_to(root).as_posix(), sha256=digest, date=activity.date,
                timezone=zone.key, observed_at=_stamp(start), evidence="reconstructed", sport=parsed.sport,
                sub_sport=parsed.sub_sport, device_name=parsed.device_name, has_stryd_power=parsed.has_stryd_power,
                avg_hr=parsed.avg_hr, avg_power=parsed.avg_power, efficiency_factor=parsed.efficiency_factor,
                decoupling_pct=parsed.decoupling_pct, duration_min=parsed.duration_sec / 60,
                tss=parsed.tss, mechanical_strain=parsed.mechanical_strain, record_count=parsed.record_count,
                activity=activity.to_dict())


def _scan_fit(root, rows, zone, now, stats, workers, nonactivities):
    paths = sorted(path for folder in (root / "fit_files", root / "garmin/activities/fit_files")
                   for path in folder.rglob("*") if path.is_file() and path.suffix.lower() == ".fit")
    stats["present"] = bool(paths)
    pending = {}
    for path in paths:
        key = path.relative_to(root).as_posix()
        digest = _digest(path)
        if digest in nonactivities:
            stats["excluded"] += 1
        elif rows.get(key, {}).get("sha256") != digest:
            pending[path] = digest
        else:
            stats["accepted"] += 1

    def accept(parsed):
        for (path, digest), result in zip(pending.items(), parsed, strict=True):
            row = _fit(path, result, digest, root, zone, now)
            if row:
                rows[row["source"]] = row
                stats["accepted"] += 1
            else:
                stats["excluded"] += 1
                if not result.ok:
                    stats["parse_errors"] += 1
                elif not result.start_time or result.duration_sec <= 0:
                    nonactivities.add(digest)

    if workers > 1 and pending:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            accept(pool.map(parse_fit_file, pending, chunksize=8))
    else:
        accept(map(parse_fit_file, pending))

    # Reapply the existing hardware priorities over the whole timeline, including late arrivals.
    summaries = []
    for key, row in rows.items():
        if row["kind"] == "fit":
            summaries.append(ParsedActivity(Path(key), start_time=_utc(row["observed_at"]), sport=row["sport"],
                                            duration_sec=row["duration_min"] * 60, device_name=row["device_name"],
                                            record_count=row["record_count"]))
    _, duplicates = deduplicate_activities(summaries)
    rejected = {activity.file_path.as_posix() for activity, _, _ in duplicates}
    stats["duplicates"] = len(rejected)
    for item in summaries:
        key = item.file_path.as_posix()
        rows[key] = dict(rows[key], duplicate=key in rejected)


def _coverage(rows, sources):
    dates = defaultdict(set)
    for row in rows.values():
        if row.get("duplicate"):
            continue
        kind = row["kind"]
        dates[kind].add(row["date"])
        sources[kind]["records"] += 1
    for kind, days in dates.items():
        first, last = min(days), max(days)
        span = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
        sources[kind].update(first_day=first, last_day=last, observed_days=len(days),
                             unobserved_days=span - len(days))


def import_history(ledger, root=DATA_DIR, timezone_name="America/Chicago", *, apply=False, workers=1, now=None):
    """Preview or commit changed records and their checkpoint in one ledger transaction."""
    root = Path(root)
    zone = ZoneInfo(timezone_name)
    started = _utc(now or datetime.now(timezone.utc))
    if workers < 1:
        raise ValueError("Use at least one worker")
    previous, sync = _latest(ledger, started)
    rows = {key: event["payload"] for key, event in previous.items()}
    sources = {kind: dict(records=0, accepted=0, duplicates=0, conflicts=0, excluded=0, parse_errors=0)
               for kind in SOURCES}
    files = {kind: root / "garmin/wellness" / config[0] for kind, config in WELLNESS.items()}
    files["lifting"] = root / "lifting/parsed_lifting_history.json"
    for kind, path in files.items():
        stats = sources[kind]
        stats["present"] = path.is_file()
        if not stats["present"]:
            continue
        daily = _daily(path, kind, root, zone, started.astimezone(zone).date(), stats)
        stats["accepted"] = len(daily)
        for key, row in daily.items():
            if key in rows:
                row["timezone"] = rows[key]["timezone"]  # Garmin calendarDate is already local.
            rows[key] = row
    nonactivities = set(sync.get("payload", {}).get("nonactivities", []))
    _scan_fit(root, rows, zone, started, sources["fit"], workers, nonactivities)
    _coverage(rows, sources)
    changed = [(key, row) for key, row in rows.items() if key not in previous or previous[key]["payload"] != row]
    finished = _utc(now or datetime.now(timezone.utc))
    payload = {"sources": sources, "timezone": zone.key, "checked_at": _stamp(finished),
               "nonactivities": sorted(nonactivities)}
    last = sync.get("available_at")
    if apply:
        if not any(item["present"] for item in sources.values()):
            raise ValueError("No source files available")
        if not any(item["accepted"] for item in sources.values()):
            raise ValueError("No usable history records")
        records = [("history", key, finished, row) for key, row in changed]
        ledger._record([*records, ("sync", "history", finished, payload)])
        last = _stamp(finished)
    return dict(_status(payload, last, finished.astimezone(zone)), dry_run=not apply, changed=len(changed))


def add_commands(sub):
    initial = sub.add_parser("import-history", help="Preview private Garmin, FIT and lifting imports")
    initial.add_argument("--apply", action="store_true")
    daily = sub.add_parser("sync-history", help="Import changes from local caches")
    mode = daily.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--daily", action="store_true", help="Keep running locally and retry failures")
    for parser in (initial, daily):
        parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
        parser.add_argument("--workers", type=int, default=1)
    sub.add_parser("history-status", help="Last successful import and source coverage")


def _daily_loop(ledger, args):
    """Run immediately, then once per 24 hours. Never install a system service."""
    if args.workers < 1:
        raise ValueError("Use at least one worker")
    ZoneInfo(args.timezone)
    try:
        while True:
            try:
                report = import_history(ledger, args.data_dir, args.timezone, apply=True, workers=args.workers)
            except (ValueError, OSError, sqlite3.Error) as exc:
                print(f"Import failed ({type(exc).__name__}). Retrying in 15 minutes.", flush=True)
                time.sleep(900)
            else:
                print(json.dumps(report, sort_keys=True), flush=True)
                time.sleep(86400)
    except KeyboardInterrupt:
        return "Daily import stopped."


def execute(args):
    ledger = CoachLedger(args.ledger)
    if args.cmd == "history-status":
        return history_status(ledger, datetime.now(timezone.utc))
    if args.cmd == "sync-history" and args.daily:
        return _daily_loop(ledger, args)
    apply = args.apply if args.cmd == "import-history" else not args.dry_run
    return import_history(ledger, args.data_dir, args.timezone, apply=apply, workers=args.workers)
