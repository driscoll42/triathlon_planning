from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json

import pytest

from triplan.io.coach_handoff import (
    FakeCalendar,
    HandoffError,
    apply_handoff,
    approve_handoff,
    stage_handoff,
)


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
CONTEXT = {
    "plan_revision": "r1", "preview_id": "p1",
    "control_state": {"active_revision": "r1", "paused": False, "needs_review": False},
}


def swim(day="2026-12-19"):
    return {
        "athleteId": 1, "workoutDay": day, "workoutTypeValueId": 1, "title": "Swim",
        "totalTimePlanned": 0.5,
        "structure": {
            "poolLength": 25, "visualizationDistanceUnit": "meter",
            "structure": [{"steps": [
                {"length": {"value": 100, "unit": "meter"}, "targets": [{"minValue": 80}]},
                {"length": {"value": 30, "unit": "second"}, "targets": []},
            ]}],
        },
    }


def stage(provider, changes):
    staged = stage_handoff(provider, **CONTEXT, changes=changes)
    return staged, approve_handoff(staged, approved_at=NOW, expires_at=NOW + timedelta(minutes=5))


def apply(provider, staged, approval, **kwargs):
    return apply_handoff(staged, approval, provider, **({"as_of": NOW, **CONTEXT} | kwargs))


def test_exact_local_readback_and_duplicate_retry_with_new_and_updated_records():
    provider = FakeCalendar()
    provider.simulate_remote_edit("update", {**swim(), "workoutId": 15})
    staged, approval = stage(provider, {"new": swim(), "update": swim("2026-12-20")})
    assert provider.read("new") is None
    result = apply(provider, staged, approval)
    assert result.remote_ids == {"new": 16, "update": 15}
    assert result.calendar_verified and result.device_delivery == "unverified"
    assert provider.read("update") == {**swim("2026-12-20"), "workoutId": 15}
    assert apply(provider, staged, approval) == result
    assert provider.write_count == 2


def test_expiry_changed_preview_payload_revision_and_pause_block_before_any_write():
    provider = FakeCalendar()
    staged, approval = stage(provider, {"new": swim()})
    other, _ = stage(provider, {"new": swim("2026-12-20")})
    with pytest.raises(HandoffError, match="expired approval"):
        apply(provider, staged, approval, as_of=approval.expires_at)
    with pytest.raises(HandoffError, match="expired approval"):
        apply(provider, other, approval)
    with pytest.raises(HandoffError, match="inputs changed"):
        apply(provider, staged, approval, preview_id="p2")
    with pytest.raises(HandoffError, match="inputs changed"):
        apply(provider, staged, approval, plan_revision="r2", control_state={"active_revision": "r2"})
    with pytest.raises(HandoffError, match="paused"):
        apply(provider, staged, approval, control_state={"active_revision": "r1", "paused": True})
    with pytest.raises(HandoffError, match="inputs changed"):
        apply(provider, staged, approval, control_state={**CONTEXT["control_state"], "reason": "resumed"})
    assert provider.write_count == 0


def test_changed_remote_identity_rejected_before_earlier_operation():
    provider = FakeCalendar()
    provider.simulate_remote_edit("z", {**swim(), "workoutId": 25})
    staged, approval = stage(provider, {"a": swim(), "z": None})
    provider.simulate_remote_edit("z", {**swim(), "workoutId": 26})
    with pytest.raises(HandoffError, match="Remote calendar changed for z"):
        apply(provider, staged, approval)
    assert provider.read("a") is None and provider.write_count == 0


def test_partial_failure_reuses_write_receipt():
    provider = FakeCalendar()
    staged, approval = stage(provider, {"a": swim(), "b": swim()})
    provider.fail_after_write_for = "a"
    with pytest.raises(HandoffError, match="response lost"):
        apply(provider, staged, approval)
    assert provider.read("a")["workoutId"] == 1 and provider.read("b") is None
    assert apply(provider, staged, approval).remote_ids == {"a": 1, "b": 2}
    assert provider.write_count == 2


@pytest.mark.parametrize("field", ["step_order", "unit", "duration", "target", "pool_length", "local_date", "remote_id"])
def test_readback_mismatch_is_reported(field):
    class AlteredReadback(FakeCalendar):
        def read(self, session_id):
            value = super().read(session_id)
            if value is None:
                return None
            changed = deepcopy(value)
            structure = changed["structure"]
            steps = structure["structure"][0]["steps"]
            if field == "step_order":
                steps.reverse()
            elif field == "unit":
                steps[0]["length"]["unit"] = "yard"
            elif field == "duration":
                steps[1]["length"]["value"] = 20
            elif field == "target":
                steps[0]["targets"][0]["minValue"] = 90
            elif field == "pool_length":
                structure["poolLength"] = 50
            elif field == "local_date":
                changed["workoutDay"] = "2026-12-20"
            else:
                changed["workoutId"] = 500
            return changed

    provider = AlteredReadback()
    staged, approval = stage(provider, {"a": swim()})
    with pytest.raises(HandoffError, match="readback differs"):
        apply(provider, staged, approval)


def test_structured_json_readback_and_deletion():
    class EncodedReadback(FakeCalendar):
        def read(self, session_id):
            value = super().read(session_id)
            if value is not None:
                value["structure"] = json.dumps(value["structure"])
            return value

    provider = EncodedReadback()
    provider.simulate_remote_edit("drop", swim())
    staged, approval = stage(provider, {"drop": None, "new": swim()})
    assert apply(provider, staged, approval).remote_ids == {"drop": None, "new": 2}
    assert provider.read("drop") is None


def test_competing_approvals_cannot_overwrite_the_winner():
    provider = FakeCalendar()
    requests = [stage(provider, {"s": swim(day)}) for day in ("2026-12-20", "2026-12-21")]

    def attempt(request):
        try:
            apply(provider, *request)
        except HandoffError as error:
            assert "Remote calendar changed" in str(error)
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, requests))
    assert sum(results) == provider.write_count == 1
    assert provider.read("s")["workoutDay"] == ("2026-12-20", "2026-12-21")[results.index(True)]


def test_lost_response_then_remote_change_blocks_retry_and_remaining_operations():
    provider = FakeCalendar()
    request = stage(provider, {"a": swim(), "b": swim()})
    provider.fail_after_write_for = "a"
    with pytest.raises(HandoffError, match="response lost"):
        apply(provider, *request)
    provider.simulate_remote_edit("a", {**swim("2026-12-22"), "workoutId": 1})
    with pytest.raises(HandoffError, match="Remote calendar changed"):
        apply(provider, *request)
    assert provider.read("b") is None and provider.write_count == 1
