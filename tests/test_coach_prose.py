"""Test the study with synthetic responses. Never contact a model during pytest."""
import json

from scripts import study_coach_prose as study


def test_offline_blinding_and_frozen_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "OUT", tmp_path)
    calls = []

    def fake(endpoint, data=None):
        if endpoint in {"tags", "ps"}:
            return {"models": [dict(name=study.MODEL, digest=study.DIGEST, size=100, size_vram=0)]}
        assert endpoint == "chat" and data["model"] == study.MODEL
        assert data["options"]["num_gpu"] == 0
        calls.append(json.loads(data["messages"][1]["content"]))
        return {"message": {"content": "candidate"}, "done_reason": "stop"}

    monkeypatch.setattr(study, "local", fake)
    study.main(cpu=True)
    report = json.loads((tmp_path / "cpu/results.json").read_text())
    pairs = json.loads((tmp_path / "cpu/blind.json").read_text())
    assert len(calls) == len(report["results"]) == 40
    assert len(pairs) == 8 and report["model_side"].count("A") == 4
    assert calls == [row["facts"] for row in pairs] * 5
    controls = []
    for pair, side in zip(pairs, report["model_side"], strict=True):
        assert set(pair) == {"case", "facts", "A", "B"}
        assert pair[side] == "candidate"
        controls.append(pair["B" if side == "A" else "A"])
    assert "paused" in controls[1]
    assert "unknown" in controls[2]
    assert "ambiguous" in controls[3]
    assert "4/10" in controls[4]
    assert "other_session_today" in pairs[5]["facts"]


def test_wrong_model_fails_before_inference(monkeypatch):
    import pytest
    monkeypatch.setattr(study, "local", lambda endpoint: {"models": []})
    with pytest.raises(RuntimeError, match="missing or changed"):
        study.main()
