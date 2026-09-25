"""Doctor certification preflight gates (cycle 2).

`doctor --profile primary` must preflight the same certification gates the run
command enforces (valid + <24h old); otherwise `ready: true` could lie to the
operator hours before the run fails at startup. Also surfaces an expiring-
within-4h flag so soaks can be re-certified proactively.
"""

import asyncio
import json
import time

from exchange_q.artifacts import save_artifact
from exchange_q.cli import _PROVIDER_CLASSES, _doctor, _parser
from exchange_q.models import ModelArtifact


def _write_artifact(tmp_path):
    save_artifact(
        str(tmp_path / "artifact.json"),
        ModelArtifact(
            "normalized_born_v1",
            (0.1, -0.2, 0.05, 0.01, 0.3),
            400,
            purpose="primary",
            calibration_status="fitted",
            calibration_rows=100,
            calibration_intercept=0.0,
            calibration_slope=1.0,
        ),
    )


def _study(tmp_path, artifact=True):
    study = {
        "artifact": str(tmp_path / "artifact.json") if artifact else "missing.json",
        "provider_certification": str(tmp_path / "cert.json"),
        "provider": "kucoin-sequenced",
        "symbol": "btcusdt",
        "target_eligible": 5,
    }
    if artifact:
        _write_artifact(tmp_path)
    (tmp_path / "cert.json").write_text(json.dumps(_certification()), encoding="utf-8")
    return study


def _certification(*, valid=True, age_hours=0.0):
    return {
        "provider": "kucoin-sequenced",
        "symbol": "btcusdt",
        # Pin to the LIVE runtime revision so this suite keeps depicting a
        # currently-valid certification across adapter bumps (the doctor and
        # run gates both refuse a revision mismatch by design).
        "adapter_revision": _PROVIDER_CLASSES["kucoin-sequenced"].adapter_revision,
        "valid": valid,
        "issued_at_ms": int(time.time() * 1000 - age_hours * 3600000),
        "replay_results": {"passed": True},
        "fault_results": {"passed": True},
        "live_soak": {"passed": True, "duration_s": 300},
    }


def _run_doctor(tmp_path, study):
    parser = _parser()
    args = parser.parse_args(
        ["doctor", "--profile", "primary", "--study", str(study)]
    )
    return asyncio.run(_doctor(parser, args))


def _checks(tmp_path, capsys):
    import json as _json

    raw = capsys.readouterr().out
    return _json.loads(raw[raw.index("{") :])


def test_doctor_preflights_invalid_certification(tmp_path, capsys):
    study = _study(tmp_path)
    (tmp_path / "cert.json").write_text(
        json.dumps(_certification(valid=False)), encoding="utf-8"
    )
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    exit_code = _run_doctor(tmp_path, study_path)
    checks = _checks(tmp_path, capsys)
    assert exit_code == 2
    assert checks["certification_valid"] is False
    assert checks["ready"] is False


def test_doctor_preflights_stale_certification(tmp_path, capsys):
    study = _study(tmp_path)
    (tmp_path / "cert.json").write_text(
        json.dumps(_certification(age_hours=25.0)), encoding="utf-8"
    )
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    exit_code = _run_doctor(tmp_path, study_path)
    checks = _checks(tmp_path, capsys)
    assert exit_code == 2
    assert checks["certification_age_hours"] >= 24.0
    assert checks["ready"] is False


def test_doctor_fails_closed_on_corrupted_certification_json(tmp_path, capsys):
    study = _study(tmp_path)
    (tmp_path / "cert.json").write_text("{not valid json", encoding="utf-8")
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    exit_code = _run_doctor(tmp_path, study_path)
    checks = _checks(tmp_path, capsys)
    assert exit_code == 2
    assert checks["certification_parse_error"] is True
    assert checks["ready"] is False


def test_doctor_flags_certification_expiring_within_4h(tmp_path, capsys):
    study = _study(tmp_path)
    (tmp_path / "cert.json").write_text(
        json.dumps(_certification(age_hours=21.0)), encoding="utf-8"
    )
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    _run_doctor(tmp_path, study_path)
    checks = _checks(tmp_path, capsys)
    assert checks["ready"] is True
    assert checks["certification_expiring_within_4h"] is True


def test_doctor_healthy_fresh_certification(tmp_path, capsys):
    study = _study(tmp_path)
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    exit_code = _run_doctor(tmp_path, study_path)
    checks = _checks(tmp_path, capsys)
    assert exit_code == 0
    assert checks["certification_valid"] is True
    assert checks["certification_expiring_within_4h"] is False
    assert checks["ready"] is True
