from datetime import date, timedelta

from triplan.control.coach_research import eligibility, run


def test_missing_labels_not_negative_outcomes():
    rows = [{"kind": "check_in", "available_at": "2026-02-01", "date": "2026-01-01",
             "values": {"illness": None}}]
    assert not any(x["eligible"] for x in eligibility(rows).values())
    assert eligibility(rows)["EXP-015"]["counts"]["confirmed_healthy_days"] == 0
    assert run("EXP-014", {"records": rows}, 5)["promote"] is False


def test_sensor_challenge_disjoint_known_steps_and_no_mutation():
    rows = [{"kind": "fit", "device_provenance": "stryd", "device_name": "watch",
             "avg_power": 200, "duration_min": 30,
             "observed_at": (date(2020, 1, 1) + timedelta(days=i)).isoformat()}
            for i in range(275)]
    result = run("EXP-015", {"records": rows}, 5)
    assert result["deterministic"] and not result["promote"]
    for method in ("median", "bayes"):
        trial = result["sensor"][0][method]
        assert trial["detections"] == 20 and trial["clean"] == 0
    assert all(r["avg_power"] == 200 for r in rows)
    rows[0]["duplicate"] = True
    assert run("EXP-015", {"records": rows}, 1)["sensor"][0]["status"] == "insufficient_windows"
