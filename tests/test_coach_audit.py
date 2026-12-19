from datetime import date, datetime, timedelta, timezone

from triplan.control.actuals import CompletedActivity
from triplan.control.coach_audit import _fit_records, _ledger_records, snapshot
from triplan.control.coach_cold_start import eligible_cutoffs
from triplan.control.coach_ledger import CoachLedger
from triplan.io.fit_ingest import ParsedActivity


def test_late_upload_does_not_change_a_prior_audit_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr("triplan.control.coach_audit.REPO_ROOT", tmp_path)
    path = tmp_path / "ledger.sqlite3"
    ledger = CoachLedger(path)
    start = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    cutoff = start + timedelta(days=1)
    ledger.record_actual(
        CompletedActivity("ride", "2026-12-14", "Bike", 35),
        start_at=start, available_at=start + timedelta(hours=2), timezone="America/Chicago",
    )

    def known(at):
        return snapshot(list(_ledger_records(path, "America/Chicago")), at.isoformat())

    before = known(cutoff)
    assert [row["event_key"] for row in before] == ["ride"]
    ledger.record_actual(
        CompletedActivity("swim", "2026-12-14", "Swim", 20),
        start_at=start, available_at=cutoff + timedelta(hours=1), timezone="America/Chicago",
    )
    assert known(cutoff) == before
    assert [row["event_key"] for row in known(cutoff + timedelta(days=1))] == ["ride", "swim"]


def test_cold_start_requires_certified_rest_and_contiguous_reference():
    start = date(2025, 1, 1)
    rows = [
        {
            "date": (start + timedelta(days=offset)).isoformat(),
            "run_strain": 0, "run_tss": 0, "verified_complete": True,
        }
        for offset in range(442)
    ]
    cutoffs = eligible_cutoffs(rows)
    assert len(cutoffs) == 12
    assert [len(cutoff) for cutoff in cutoffs] == list(range(365, 443, 7))
    rows[15]["verified_complete"] = False
    assert eligible_cutoffs(rows) == ()


def test_identical_fit_copies_count_once_and_edge_wins_overlapping_ride(tmp_path, monkeypatch):
    monkeypatch.setattr("triplan.control.coach_audit.REPO_ROOT", tmp_path)
    edge_path = tmp_path / "edge.fit"
    copy_path = tmp_path / "copy.fit"
    watch_path = tmp_path / "watch.fit"
    seen = []

    def parse(path):
        seen.append(path)
        return ParsedActivity(
            path, start_time=datetime(2026, 12, 14, 23), sport="Bike", duration_sec=1800,
            device_name="Enduro 3" if path == watch_path else "Edge 530",
        )

    monkeypatch.setattr("triplan.control.coach_audit.parse_fit_file", parse)
    paths = [copy_path, edge_path, watch_path]
    digests = {copy_path: "same", edge_path: "same", watch_path: "different"}
    rows = list(_fit_records(paths, digests, "America/Chicago", 1))
    assert seen == [edge_path, watch_path]
    assert [row["duplicate"] for row in rows] == [True, False, True]
    assert all(row["date"] == "2026-12-14" for row in rows)
    assert all(row["available_at"] is None for row in rows)
