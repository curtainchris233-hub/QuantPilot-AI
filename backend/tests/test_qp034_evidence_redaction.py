"""QP-034 evidence is distributable without raw market values."""

from __future__ import annotations

import hashlib
import importlib.util
import csv
import json
import re
import shutil
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = (
    ROOT
    / "docs"
    / "qp38"
    / "证据"
    / "QP-034-行情成交量复权4H-20261205"
)


def _load_script(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


redaction = _load_script(
    "qp034_redact_evidence",
    ROOT / "scripts" / "qp034_redact_evidence.py",
)
contract = _load_script(
    "qp030_release_contract_redaction_test",
    ROOT / "scripts" / "qp030_release_contract.py",
)


def _load_json(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def _tree_digests(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _fixture_daily_rows() -> list[dict]:
    groups = (
        ("us_equity", [f"US{index:02d}" for index in range(15)], "yahoo_v8", "PROHIBITED"),
        ("hk_equity", [f"{700 + index:04d}.HK" for index in range(8)], "yahoo_v8", "PROHIBITED"),
        ("a_share", [f"A{index:02d}.SH" for index in range(10)], "tencent", "NOT_VERIFIED"),
        ("crypto", [f"C{index:02d}-USDT" for index in range(7)], "okx_public", "NOT_VERIFIED"),
    )
    rows: list[dict] = []
    a_verified = 0
    for market, symbols, source, authorization in groups:
        for symbol_index, symbol in enumerate(symbols):
            for day in range(20):
                if market == "crypto":
                    stored_unit = raw_unit = "base_unit"
                    verification = "NOT_INDEPENDENTLY_VERIFIED"
                elif market == "a_share" and symbol == "A09.SH":
                    stored_unit = raw_unit = "share"
                    verification = "QUARANTINED"
                elif market == "a_share":
                    stored_unit = "share"
                    raw_unit = "lot"
                    if symbol_index < 3 and day == 0:
                        verification = "VERIFIED_BY_RAW_PROVIDER_VOLUME"
                        a_verified += 1
                    else:
                        verification = "NOT_INDEPENDENTLY_VERIFIED"
                else:
                    stored_unit = raw_unit = "share"
                    verification = "NOT_INDEPENDENTLY_VERIFIED"
                rows.append(
                    {
                        "market": market,
                        "symbol": symbol,
                        "date": f"2026-01-{day + 1:02d}",
                        "open": 1.0,
                        "high": 1.1,
                        "low": 0.9,
                        "close": 1.0,
                        "volume": 10.0,
                        "currency": "USD",
                        "exchange_timezone": "UTC",
                        "source": source,
                        "source_authorization": authorization,
                        "adjustment": "unadjusted",
                        "provider_raw_volume_unit": raw_unit,
                        "normalized_volume_unit": stored_unit,
                        "stored_volume_unit": stored_unit,
                        "volume_unit_verification": verification,
                        "volume_unit_quarantine_reason": None,
                        "row_shape_pass": True,
                    }
                )
    assert a_verified == 3
    assert len(rows) == 800
    return rows


CSV_FIELDS = [
    "market",
    "symbol",
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "currency",
    "exchange_timezone",
    "source",
    "adjustment",
    "provider_raw_volume_unit",
    "normalized_volume_unit",
    "stored_volume_unit",
    "volume_unit_verification",
    "volume_unit_quarantine_reason",
    "row_shape_pass",
]


def test_qp034_evidence_tree_is_sanitized_and_complete():
    audit = _load_json(EVIDENCE / "audit-summary.json")
    assert audit["task"] == "QP-034"
    assert audit["schema_version"] == 2
    assert audit["binding"]["task"] == "QP-034"
    assert audit["binding"]["schema_version"] == 1
    assert re.fullmatch(r"[0-9a-f]{7,64}", audit["binding"]["release_commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", audit["binding"]["source_digest"])
    if audit["binding"]["source_paths"] != list(redaction.SOURCE_PATHS):
        legacy_gate = contract.load_qp034_gate(
            EVIDENCE / "audit-summary.json",
            repo_root=ROOT,
        )
        assert legacy_gate["release_allowed"] is False
    assert audit["preliminary_binding"] is (
        audit["binding"]["source_files_clean"] is not True
    )
    assert redaction.validate_sanitized_tree(EVIDENCE) == []
    assert not (EVIDENCE / "daily-matrix.csv").exists()
    assert not (EVIDENCE / "daily-matrix.json").exists()
    assert not (EVIDENCE / "offline-samples").exists()
    assert redaction.verify_sha256sums(EVIDENCE) == []


def test_qp034_exact_failure_conclusions_survive_redaction():
    audit = _load_json(EVIDENCE / "audit-summary.json")
    daily = audit["results"]["daily_matrix"]
    assert daily["target_days"] == 800
    assert daily["selected_symbols"] == 40
    assert daily["rows_by_source_authorization"] == {
        "AUTHORIZED": 0,
        "PROHIBITED": 460,
        "NOT_VERIFIED": 340,
    }
    assert daily["ohlcv_shape_pass_rows"] == 800
    assert daily["ohlcv_shape_fail_rows"] == 0
    assert daily["volume_unit_verified_rows"] == 3
    assert daily["volume_unit_unverified_rows"] == 777
    assert daily["volume_unit_quarantined_rows"] == 20
    assert daily["volume_unit_verification_counts"] == {
        "VERIFIED_BY_RAW_PROVIDER_VOLUME": 3,
        "NOT_INDEPENDENTLY_VERIFIED": 777,
        "QUARANTINED": 20,
    }
    assert daily["ohlcv_matrix_pass"] is True
    assert daily["volume_unit_matrix_pass"] is False
    assert daily["formal_acceptance"] == "BLOCKED_SOURCE_AUTHORIZATION"
    assert "symbols" not in daily

    technical = audit["results"]["four_hour"]["technical_results"]
    assert technical["us_equity"]["status"] == "PARTIAL"
    assert technical["us_equity"]["source_authorization"] == "PROHIBITED"
    assert technical["a_share"]["status"] == "OK"
    assert technical["a_share"]["source_authorization"] == "NOT_VERIFIED"
    assert technical["crypto"]["status"] == "PARTIAL"
    assert technical["crypto"]["source_authorization"] == "NOT_VERIFIED"
    assert technical["hk_equity"]["status"] == "UNSUPPORTED"
    assert (
        audit["results"]["four_hour"]["formal_acceptance"]
        == "BLOCKED_SOURCE_AUTHORIZATION"
    )
    assert audit["results"]["market_clocks"]["scenario_count"] == 10
    assert audit["results"]["market_clocks"]["passed_count"] == 10
    assert audit["results"]["backtest_rejections"]["rejected_case_count"] == 5
    assert audit["results"]["backtest_rejections"]["control_passed"] is True
    assert (
        audit["acceptance_boundary"]["formal_qp034_acceptance"]
        == "BLOCKED_BY_AUTHORIZATION"
    )


def test_qp034_raw_manifest_contains_hashes_not_market_values():
    manifest = _load_json(EVIDENCE / "raw-source-manifest.json")
    entries = manifest["entries"]
    paths = {entry["path"] for entry in entries}
    assert "daily-matrix.csv" in paths
    assert "daily-matrix.json" in paths
    assert "offline-samples/a-stock-600519-m60.json" in paths
    assert "offline-samples/okx-btcusdt-60m.json" in paths
    for entry in entries:
        assert set(entry) == {"path", "sha256", "size_bytes"}
        assert not Path(entry["path"]).is_absolute()
        assert re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
        assert isinstance(entry["size_bytes"], int) and entry["size_bytes"] > 0


def test_qp034_gate_fails_for_quality_not_format():
    audit = _load_json(EVIDENCE / "audit-summary.json")
    gate = contract.load_qp034_gate(
        EVIDENCE / "audit-summary.json",
        repo_root=ROOT,
        release_commit=audit["binding"]["release_commit"],
        source_digest=audit["binding"]["source_digest"],
    )
    assert gate["release_allowed"] is False
    assert gate["status"] == "FAIL"
    assert gate["checks"]["evidence_schema"] is True
    assert gate["checks"]["evidence_task"] is True
    assert gate["checks"]["binding_task"] is True
    # The tracked evidence predates the hardened source set; it must remain
    # distinguishable from a freshly bound, acceptable acceptance package.
    assert gate["checks"]["source_digest_binding"] is False
    assert gate["authorization_rows"] == {
        "AUTHORIZED": 0,
        "PROHIBITED": 460,
        "NOT_VERIFIED": 340,
    }
    assert gate["volume_unit_verification_counts"] == {
        "VERIFIED_BY_RAW_PROVIDER_VOLUME": 3,
        "NOT_INDEPENDENTLY_VERIFIED": 777,
        "QUARANTINED": 20,
    }
    failures = "\n".join(gate["failures"])
    assert "authorized_rows_minimum" in failures
    assert "no_prohibited_rows" in failures
    assert "volume_unit_matrix" in failures
    assert "no_unverified_volume_rows" in failures
    assert "four_hour_formal_acceptance" in failures
    assert "acceptance_boundary" in failures
    assert "source_digest_binding" in failures
    assert "approval record is missing" not in failures


def test_qp034_sanitizer_is_idempotent(tmp_path):
    evidence = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, evidence)
    first = _tree_digests(evidence)
    report = redaction.sanitize_evidence(evidence, ROOT)
    second = _tree_digests(evidence)
    assert report["status"] == "SANITIZED"
    assert first == second
    assert redaction.validate_sanitized_tree(evidence) == []
    assert redaction.verify_sha256sums(evidence) == []


def test_qp034_sanitizer_removes_raw_rows_and_samples(tmp_path):
    evidence = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, evidence)
    (evidence / "raw-source-manifest.json").unlink()
    rows = _fixture_daily_rows()
    redaction.write_json(evidence / "daily-matrix.json", {"rows": rows})
    with (evidence / "daily-matrix.csv").open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=CSV_FIELDS,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)
    samples = evidence / "offline-samples"
    samples.mkdir()
    redaction.write_json(
        samples / "a-stock-600519-m60.json",
        {"bars": [{"date": "2026-01-01", "open": 1.0, "close": 1.0}]},
    )
    redaction.write_json(
        samples / "okx-btcusdt-60m.json",
        {"bars": [{"date": "2026-01-01", "open": 1.0, "close": 1.0}]},
    )

    report = redaction.sanitize_evidence(evidence, ROOT)

    assert report["raw_manifest_entries"] >= 16
    assert not (evidence / "daily-matrix.csv").exists()
    assert not (evidence / "daily-matrix.json").exists()
    assert not samples.exists()
    manifest = _load_json(evidence / "raw-source-manifest.json")
    paths = {entry["path"] for entry in manifest["entries"]}
    assert "daily-matrix.csv" in paths
    assert "daily-matrix.json" in paths
    assert "offline-samples/a-stock-600519-m60.json" in paths
    assert "offline-samples/okx-btcusdt-60m.json" in paths
    assert redaction.validate_sanitized_tree(evidence) == []
    assert redaction.verify_sha256sums(evidence) == []


def test_qp034_validator_rejects_raw_values_and_local_paths(tmp_path):
    (tmp_path / "unsafe.json").write_text(
        json.dumps({"open": 1.0, "high": 2.0}),
        encoding="utf-8",
    )
    local_marker = "/" + "tmp/" + "private"
    (tmp_path / "unsafe.txt").write_text(local_marker, encoding="utf-8")
    errors = redaction.validate_sanitized_tree(tmp_path)
    assert any("forbidden raw field" in error for error in errors)
    assert any("contains '/tmp/'" in error for error in errors)


def test_qp034_daily_redaction_preserves_strict_rejection_failure():
    rows = _fixture_daily_rows()
    rows[0]["checks"] = {"strict_bar_validation_accepts_row": False}
    summary = redaction.summarize_daily_matrix(
        {
            "rows": rows,
            "summary": {
                "strict_validation_rejection_count": 1,
                "strict_validation_rejection_codes": ["FUTURE_BAR"],
            },
        }
    )

    assert summary["strict_validation_rejection_count"] == 1
    assert summary["strict_validation_rejection_codes"] == ["FUTURE_BAR"]
    assert summary["ohlcv_matrix_pass"] is False


def test_qp034_daily_redaction_accepts_integral_float_strict_rejection_count():
    rows = _fixture_daily_rows()
    summary = redaction.summarize_daily_matrix(
        {
            "rows": rows,
            "summary": {
                "strict_validation_rejection_count": 1.0,
                "strict_validation_rejection_codes": [],
            },
        }
    )

    assert summary["strict_validation_rejection_count"] == 1
    assert summary["strict_validation_rejection_codes"] == []
    assert summary["ohlcv_matrix_pass"] is False


@pytest.mark.parametrize(
    ("filename", "loader"),
    [
        (
            "volume-unit-reconciliation.json",
            lambda path, daily: redaction._volume_summary(path, daily),
        ),
        (
            "adjustment-cases.json",
            lambda path, daily: redaction._adjustment_summary(path),
        ),
        (
            "four-hour-results.json",
            lambda path, daily: redaction._four_hour_summary(path),
        ),
    ],
)
def test_qp034_redaction_rejects_hidden_source_errors(
    tmp_path,
    filename,
    loader,
):
    path = tmp_path / filename
    redaction.write_json(
        path,
        {
            "errors": [{"error": "source unavailable"}],
            "cases": [],
            "samples": [],
        },
    )

    with pytest.raises(
        redaction.EvidenceSanitizationError,
        match="contains source errors",
    ):
        loader(path, {"volume_unit_verified_rows": 0})
