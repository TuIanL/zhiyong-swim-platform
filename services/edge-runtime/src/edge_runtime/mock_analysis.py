import json
import os
import selectors
import signal
import subprocess
import sys
import time
from uuid import UUID

from .protocol import ContractError, parse


MAX_OBSERVATION_BYTES = 16 * 1024
READY = b"ready\n"
MOCK_ERROR = {"code": "engine_error", "message": "Synthetic analysis failed", "retryable": True}


# MOCK(AG-M04): 为场馆分析 Worker 的隔离测试生成合成结果。
def mock_analysis_result(*, analysis_task_id: UUID, input_id: UUID, input_revision: int) -> dict:
    if not isinstance(analysis_task_id, UUID) or not isinstance(input_id, UUID):
        raise TypeError("analysis_task_id and input_id must be UUIDs")
    if type(input_revision) is not int or input_revision < 1:
        raise ValueError("input_revision must be a positive integer")

    return {
        "contract": "analysis-gateway",
        "contract_version": 1,
        "analysis_task_id": str(analysis_task_id),
        "input": {"input_id": str(input_id), "input_revision": input_revision},
        "analysis_profile": {"profile_id": "mock.synthetic", "profile_version": 1},
        "version_manifest": {
            "pipeline": {"id": "mock.synthetic", "version": "1.0.0"},
            "models": [],
            "pose_schema": None,
            "metrics_schema_version": "mock-1",
            "diagnostics_rule_version": None,
            "report_schema_version": None,
            "engine_build": "mock-edge/0.1.0",
            "provenance": {"kind": "mock"},
        },
        "quality_gate": {
            "status": "degraded",
            "checks": [
                {
                    "check_key": "mock.media_quality",
                    "status": "degraded",
                    "detail_code": "partial_signal",
                },
            ],
        },
        "metrics": [
            {
                "metric_key": "mock.signal_quality",
                "availability": "unavailable",
                "reason_code": "insufficient_signal",
                "evidence_refs": [],
            },
        ],
        "diagnostics": [],
        "evidence": [],
    }


def mock_worker_record(binding, position, status):
    record = {"binding": binding, "position": position, "status": status}
    if status == "checkpoint":
        record["next_position"] = 1
    elif status == "failed":
        record["error"] = dict(MOCK_ERROR)
    elif status == "succeeded":
        record["result"] = mock_analysis_result(
            analysis_task_id=UUID(binding["analysis_task_id"]),
            input_id=UUID(binding["input_id"]),
            input_revision=binding["input_revision"],
        )
    return record


# MOCK(AG-M04): 独立子进程只执行一个有界批次，通过 stdout 返回结果或停止记录。
class MockAnalysisWorker:
    def __init__(self, *, fail=False, delay=0.0):
        self.fail = fail
        self.delay = delay

    def run(self, binding, position, should_stop):
        request = json.dumps([binding, position, self.fail, self.delay], allow_nan=False).encode()
        output = bytearray()
        with subprocess.Popen(
            [sys.executable, "-m", "edge_runtime.mock_analysis"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as process, selectors.DefaultSelector() as watch:
            try:
                process.stdin.write(request)
                process.stdin.close()
                watch.register(process.stdout, selectors.EVENT_READ)
                deadline = time.monotonic() + 15
                signalled = False
                while watch.get_map() or process.poll() is None:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("analysis_worker_timeout")
                    if (not signalled and output.startswith(READY) and process.poll() is None
                            and should_stop()):
                        process.send_signal(signal.SIGTERM)
                        signalled = True
                    if not watch.get_map():
                        time.sleep(0.05)
                        continue
                    for key, _ in watch.select(0.05):
                        chunk = os.read(key.fd, 4096)
                        if chunk:
                            output.extend(chunk)
                            if len(output) > MAX_OBSERVATION_BYTES:
                                raise ContractError("analysis_worker_output_limit")
                        else:
                            watch.unregister(key.fileobj)
                if not output.startswith(READY) or (process.returncode == 20 and not signalled):
                    raise ContractError("analysis_worker_unverified")
                return {"exit_code": process.returncode, "record": parse(bytes(output[len(READY):]))}
            finally:
                if process.poll() is None:
                    process.kill()


class _MockStopped(Exception):
    pass


def _serve_mock_batch():
    binding, position, fail, delay = json.load(sys.stdin)

    def stop(*_):
        raise _MockStopped

    signal.signal(signal.SIGTERM, stop)
    try:
        sys.stdout.buffer.write(READY)
        sys.stdout.buffer.flush()
        time.sleep(delay)
        if position == 0:
            status, code = "checkpoint", 0
        elif fail:
            status, code = "failed", 2
        else:
            status, code = "succeeded", 0
        print(json.dumps(mock_worker_record(binding, position, status)), flush=True)
        return code
    except _MockStopped:
        print(json.dumps(mock_worker_record(binding, position, "stopped")), flush=True)
        return 20


if __name__ == "__main__":
    raise SystemExit(_serve_mock_batch())
