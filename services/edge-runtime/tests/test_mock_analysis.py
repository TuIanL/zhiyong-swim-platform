from uuid import UUID

import pytest

from edge_runtime.mock_analysis import mock_analysis_result


TASK_ID = UUID(int=0x33)
INPUT_ID = UUID(int=0x01)


def test_mock_result_echoes_binding_and_labels_the_synthetic_profile():
    result = mock_analysis_result(analysis_task_id=TASK_ID, input_id=INPUT_ID, input_revision=3)

    assert result["contract"] == "analysis-gateway"
    assert result["contract_version"] == 1
    assert result["analysis_task_id"] == str(TASK_ID)
    assert result["input"] == {"input_id": str(INPUT_ID), "input_revision": 3}
    assert result["analysis_profile"] == {"profile_id": "mock.synthetic", "profile_version": 1}
    assert result["version_manifest"]["provenance"] == {"kind": "mock"}
    assert result["version_manifest"]["engine_build"].startswith("mock-")
    assert result["quality_gate"]["status"] == "degraded"
    assert result["metrics"] == [
        {
            "metric_key": "mock.signal_quality",
            "availability": "unavailable",
            "reason_code": "insufficient_signal",
            "evidence_refs": [],
        },
    ]


def test_mock_results_are_deterministic_and_independent():
    binding = {"analysis_task_id": TASK_ID, "input_id": INPUT_ID, "input_revision": 1}
    first = mock_analysis_result(**binding)
    second = mock_analysis_result(**binding)

    assert first == second
    first["version_manifest"]["provenance"]["kind"] = "modified"
    assert second == mock_analysis_result(**binding)


@pytest.mark.parametrize("revision", [0, -1, True, 1.5])
def test_mock_result_rejects_invalid_input_revision(revision):
    with pytest.raises(ValueError, match="input_revision"):
        mock_analysis_result(analysis_task_id=TASK_ID, input_id=INPUT_ID, input_revision=revision)


def test_mock_result_rejects_a_non_uuid_input():
    with pytest.raises(TypeError, match="must be UUIDs"):
        mock_analysis_result(analysis_task_id=TASK_ID, input_id="not-an-id", input_revision=1)
