"""AnalysisGateway v1 离线契约检查。"""

import json
import os
import re
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry, Resource

# 使用根 pytest 的默认 CI 入口。PostgreSQL 矩阵按既有标记跳过此模块。
pytestmark = pytest.mark.sqlite

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "docs/contracts/analysis-gateway/v1"
VALID = sorted((CONTRACT / "examples/valid").glob("*.json"))
INVALID = sorted((CONTRACT / "examples/invalid").glob("*.json"))
INVALID_EVENT_HISTORIES = sorted((CONTRACT / "examples/invalid-semantic").glob("event--*.json"))

# 文件名的后缀声明失败原因。校验位置、规则及被拒绝的字段，避免接受无关失败。
EXPECTED_SCHEMA_ERRORS = {
    "bad-binding": (("binding", "capture_id"), "pattern", ""),
    "bad-report-version": (("report_schema_version",), "const", ""),
    "freestyle-published": (("publication_state",), "const", ""),
    "freestyle-sensitive": ((), "additionalProperties", "raw_frame"),
    "unknown-field": ((), "additionalProperties", "invented_field"),
    "bad-contract-version": (("contract_version",), "const", ""),
    "venue-missing-id": (("source",), "required", "device_id"),
    "personal-with-site-id": (("source",), "additionalProperties", "site_id"),
    "unknown-source-kind": (("source", "kind"), "const", ""),
    "multi-media-no-alignment": (("media_alignment",), "required", "status"),
    "multi-media-no-view-label": (("media", 1, "view_label"), "type", ""),
    "multi-media-no-alignment-evidence": (("media_alignment",), "required", "alignment_evidence_ref"),
    "available-without-value": (("metrics", 0), "required", "value"),
    "unavailable-with-value": (("metrics", 1), "not", "value"),
    "blocked-without-reason": (("metrics", 2), "required", "reason_code"),
    "missing-manifest": ((), "required", "version_manifest"),
    "missing-analysis-run-id": ((), "required", "analysis_run_id"),
    "missing-input-revision": ((), "required", "input_revision"),
    "missing-contract-version": ((), "required", "contract_version"),
    "bad-digest": (("result_digest",), "pattern", ""),
    "published-review-state": (("review_state",), "const", ""),
    "nested-missing-manifest": (("result",), "required", "version_manifest"),
    "with-url": (("evidence", 0), "additionalProperties", "url"),
    "with-path": (("report_data_ref",), "additionalProperties", "path"),
    "failed-without-error": ((), "required", "error"),
    "value-url": (("metrics", 0, "value"), "not", "https://"),
    "value-path": (("metrics", 0, "value"), "not", "/var/example/"),
    "value-windows-path": (("metrics", 0, "value"), "not", "C:"),
    "unit-url": (("metrics", 0, "unit"), "pattern", "https://"),
    "extension-path": (("extensions", "zhiyong.debug", "facts", 0, "path"), "not", "/var/example"),
    "extension-key-path": (("extensions", "zhiyong.debug"), "not", "/var/example/evidence"),
    "extension-key-url": (("extensions", "zhiyong.debug", "observations", 0), "not", "https://example.invalid/evidence"),
    "error-message-path": (("error", "message"), "not", "/var/example/"),
    "run-error-message-windows-path": (("latest_run", "error", "message"), "not", "C:"),
    "personal-extension-venue-id": (("extensions", "zhiyong.context", "nested", 0, "refs"), "not", "'site_id'"),
    "personal-edge-media": (("media", 0, "media_ref_kind"), "not", "edge_local_file"),
    "succeeded-with-error": ((), "not", "{'required': ['error']}"),
    "cancelled-with-error": ((), "not", "{'required': ['error']}"),
    "queued-with-run": (("latest_run",), "type", "'null'"),
    "terminal-run-state-mismatch": (("latest_run", "state"), "const", "'succeeded'"),
    "succeeded-run-with-error": (("latest_run",), "not", "{'required': ['error']}"),
    "succeeded-without-latest-run": ((), "required", "latest_run"),
    "succeeded-with-null-latest-run": (("latest_run",), "type", "'object'"),
    "failed-with-succeeded-latest-run": (("latest_run", "state"), "const", "'failed'"),
    "run-started-without-run-id": (("payload",), "required", "analysis_run_id"),
    "run-finished-without-attempt": (("payload",), "required", "attempt"),
    "run-finished-without-terminal-state": (("payload",), "required", "state"),
}
RESULT_INGEST_ERROR_CODES = [
    "edge_unauthorized",
    "executor_mismatch",
    "stale_run",
    "input_revision_mismatch",
    "profile_mismatch",
    "result_conflict",
    "mock_result_rejected",
    "source_not_ingestible",
]
PROFILE_ERRORS = {"unknown-profile", "bad-parameters"}
EVENT_HISTORY_ERRORS = {
    "attempt-regression": "运行 attempt 必须从 1 开始逐次加 1",
    "finish-without-start": "run_finished 缺少同一 analysis_run_id 的 run_started",
}
TRANSITIONS = {
    "accepted": {"queued", "failed", "cancelled"},
    "queued": {"running", "failed", "cancelled"},
    "running": {"succeeded", "failed", "cancelled"},
    "succeeded": set(),
    "failed": set(),
    "cancelled": set(),
}

MOCK_MARKER = re.compile(rb"MOCK\((AG-M[0-9]{2})\)")
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
REGISTER_GUIDE = Path("docs/contracts/analysis-gateway/v1/placeholders.md")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schemas():
    return {path.name.removesuffix(".schema.json"): read_json(path) for path in CONTRACT.glob("*.schema.json")}


def validator(schema, registry=Registry()):
    return Draft202012Validator(
        schema, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


@pytest.fixture(scope="module")
def validators(schemas):
    # 所有资源预加载到本地 registry。未知 URI 会失败，registry 没有网络 retrieve。
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values()
    )
    return {name: validator(schema, registry) for name, schema in schemas.items()}


def profile_key(document):
    return document["profile_id"], document["profile_version"]


@pytest.fixture(scope="module")
def profiles(validators):
    registry = read_json(CONTRACT / "profiles.json")
    validators["profiles"].validate(registry)
    entries = registry["profiles"]
    by_key = {profile_key(entry): entry for entry in entries}
    assert len(by_key) == len(entries), "存在重复 Profile 版本"
    for entry in entries:
        Draft202012Validator.check_schema(entry["parameters_schema"])
    return by_key


def profile_errors(document, profiles):
    profile = profiles.get(profile_key(document["analysis_profile"]))
    if profile is None:
        return ["unknown-profile"]
    if "parameters" in document and not validator(profile["parameters_schema"]).is_valid(document["parameters"]):
        return ["bad-parameters"]
    return []


def error_tree(errors):
    for error in errors:
        yield error
        yield from error_tree(error.context)


def test_schemas_and_enum_registries(schemas, profiles):
    assert len({schema["$id"] for schema in schemas.values()}) == len(schemas)
    for schema in schemas.values():
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        Draft202012Validator.check_schema(schema)
    assert "date-time" in Draft202012Validator.FORMAT_CHECKER.checkers
    registry = read_json(CONTRACT / "profiles.json")
    source_schemas = schemas["input-snapshot"]["properties"]["source"]["oneOf"]
    assert set(registry["source_kinds"]) == {source["properties"]["kind"]["const"] for source in source_schemas}
    media_kind = schemas["input-snapshot"]["properties"]["media"]["items"]["properties"]["media_ref_kind"]
    assert set(registry["media_ref_kinds"]) == set(media_kind["enum"])
    for error_schema in (schemas["common"], schemas["common"]["$defs"]["error"]):
        assert registry["error_codes"] == error_schema["properties"]["code"]["enum"] + RESULT_INGEST_ERROR_CODES


@pytest.mark.parametrize("unit", [
    "s", "ms", "m", "m.s-1", "%", "1", "{stroke}.min-1", "{frame}", "deg",
    "m2", "s+2", "m2{surface}", pytest.param("m." * 31 + "ms", id="64-characters"),
])
def test_ucum_style_unit_codes(unit, schemas):
    validator(schemas["common"]["$defs"]["unit_code"]).validate(unit)


@pytest.mark.parametrize(("unit", "rule"), [
    ("m/s", "pattern"),
    ("strokes/min", "pattern"),
    ("file://x", "pattern"),
    ("/var/x", "pattern"),
    (r"C:\x", "pattern"),
    ("m s", "pattern"),
    ("m//s", "pattern"),
    ("m:s", "pattern"),
    ("s\n", "pattern"),
    ("m..s", "pattern"),
    ("m.%", "pattern"),
    ("{stroke", "pattern"),
    ("", "pattern"),
    pytest.param("m." * 31 + "mss", "maxLength", id="65-characters"),
])
def test_ucum_style_unit_code_rejections(unit, rule, schemas):
    with pytest.raises(ValidationError) as failure:
        validator(schemas["common"]["$defs"]["unit_code"]).validate(unit)
    assert failure.value.validator == rule


@pytest.mark.parametrize("path", VALID, ids=lambda path: path.stem)
def test_valid_example(path, validators, profiles):
    kind = path.stem.split("--")[0]
    document = read_json(path)
    validators[kind].validate(document)
    if "analysis_profile" in document:
        assert not profile_errors(document, profiles)


def test_mock_result_submission_and_receipt():
    # MOCK(AG-M01): 同一合成任务的结果、提交与收据必须相互对应。
    submission = read_json(CONTRACT / "examples/valid/result-submission--mock.json")
    receipt = read_json(CONTRACT / "examples/valid/result-receipt--mock.json")
    task = read_json(CONTRACT / "examples/valid/task--succeeded.json")
    result = submission["result"]
    assert result == read_json(CONTRACT / "examples/valid/result--mock-success.json")
    for field in ("analysis_task_id", "analysis_profile"):
        assert submission[field] == result[field] == task[field]
    for field in ("input_id", "input_revision"):
        assert submission[field] == result["input"][field] == task["input"][field]
    assert task["state"] == task["latest_run"]["state"] == "succeeded"
    for field in ("analysis_run_id", "attempt"):
        assert submission[field] == task["latest_run"][field]
    for field in (
        "contract", "contract_version", "analysis_task_id", "analysis_run_id", "attempt", "result_digest",
    ):
        assert receipt[field] == submission[field]
    assert receipt["accepted_at"] == task["latest_run"]["finished_at"]
    assert receipt["provenance_kind"] == result["version_manifest"]["provenance"]["kind"]

    from swimplatform.jcs import canonicalize
    sample_bytes = canonicalize(result)
    assert submission["result_digest"] == sha256(sample_bytes).hexdigest()


def test_result_receipt_requires_contract(validators):
    # MOCK(AG-M01): 版本有效的合成收据仍必须声明契约名。
    receipt = read_json(CONTRACT / "examples/valid/result-receipt--mock.json")
    del receipt["contract"]
    with pytest.raises(ValidationError, match="'contract' is a required property") as failure:
        validators["result-receipt"].validate(receipt)
    assert failure.value.validator == "required"


@pytest.mark.parametrize("kind", ["result-submission", "result-receipt"])
@pytest.mark.parametrize("digest", ["A" * 64, "a" * 63, "a" * 65, "a" * 64 + "\n"])
def test_result_ingest_digest_requires_64_lowercase_hex(kind, digest, validators):
    # MOCK(AG-M01): 在合成样例中单独破坏摘要格式。
    example = read_json(CONTRACT / f"examples/valid/{kind}--mock.json")
    example["result_digest"] = digest
    with pytest.raises(ValidationError) as failure:
        validators[kind].validate(example)
    assert tuple(failure.value.absolute_path) == ("result_digest",)


def test_invalid_example_coverage():
    assert {path.stem.split("--")[1] for path in INVALID} >= EXPECTED_SCHEMA_ERRORS.keys() | PROFILE_ERRORS


@pytest.mark.parametrize("path", INVALID, ids=lambda path: path.stem)
def test_invalid_example(path, validators, profiles):
    kind, reason = path.stem.split("--", 1)
    document = read_json(path)
    errors = list(validators[kind].iter_errors(document))
    if reason == "freestyle-parameters":
        assert not errors and profile_errors(document, profiles) == ["bad-parameters"]
    elif reason in PROFILE_ERRORS:
        assert not errors, errors
        assert profile_errors(document, profiles) == [reason]
    else:
        location, rule, detail = EXPECTED_SCHEMA_ERRORS[reason]
        assert any(
            tuple(error.absolute_path) == location
            and error.validator == rule
            and detail in error.message
            for error in error_tree(errors)
        ), errors


def validate_event_history(events):
    assert events and events[0]["sequence"] == 1, "事件序号必须从 1 开始"
    assert events[0].get("state") == "accepted"
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1)), "事件编号存在缺口"
    transitions = [event["state"] for event in events if event["type"] == "state_changed"]
    for old, new in zip(transitions, transitions[1:]):
        assert new in TRANSITIONS[old], f"非法状态迁移 {old} → {new}"

    started_ids = set()
    latest = None
    for event in events:
        if event["type"] == "run_started":
            run = event["payload"]
            assert run["analysis_run_id"] not in started_ids, "重试必须分配新的 analysis_run_id"
            expected_attempt = 1 if latest is None else latest["attempt"] + 1
            assert run["attempt"] == expected_attempt, "运行 attempt 必须从 1 开始逐次加 1"
            assert latest is None or latest["state"] != "running", "上一运行结束后才能重试"
            started_ids.add(run["analysis_run_id"])
            latest = {**run, "state": "running"}
        elif event["type"] == "run_finished":
            run = event["payload"]
            assert run["analysis_run_id"] in started_ids, "run_finished 缺少同一 analysis_run_id 的 run_started"
            assert latest["state"] == "running", "run_finished 必须结束进行中的运行"
            for field in ("analysis_run_id", "attempt"):
                assert run[field] == latest[field], f"run_finished 的 {field} 与进行中的运行不一致"
            latest = run
    return latest


def validate_task_run_history(task, events):
    assert all(event["analysis_task_id"] == task["analysis_task_id"] for event in events), "事件不属于此任务"
    expected = validate_event_history(events)
    summary = task.get("latest_run")
    if expected is None:
        assert summary is None, "未开始运行的任务不能带 latest_run"
        return
    assert summary is not None, "已开始运行的任务必须带 latest_run"
    for field in ("analysis_run_id", "attempt", "state"):
        assert summary[field] == expected[field], f"latest_run.{field} 与最近运行事件不一致"


@pytest.fixture
def example_events():
    # MOCK(AG-M01): 复用合成 Profile 的事件时间线。
    return [read_json(path) for path in VALID if path.name.startswith("event--")]


def test_example_event_histories(example_events, example_succeeded_task):
    events_by_task = defaultdict(list)
    for event in example_events:
        events_by_task[event["analysis_task_id"]].append(event)
    assert events_by_task
    for events in events_by_task.values():
        validate_event_history(events)
        assert events[-1]["type"] == "state_changed"
        assert not TRANSITIONS[events[-1]["state"]], "样例须包含完整生命周期"
    validate_task_run_history(example_succeeded_task, events_by_task[example_succeeded_task["analysis_task_id"]])


def test_running_task_resolves_latest_start(example_events):
    # MOCK(AG-M01): 合成任务在第一轮运行开始后的快照。
    task = read_json(CONTRACT / "examples/valid/task--running.json")
    first_finish = next(index for index, event in enumerate(example_events) if event["type"] == "run_finished")
    validate_task_run_history(task, example_events[:first_finish])


def test_failed_before_run_has_no_latest_run(example_events, validators):
    # MOCK(AG-M01): 输入不可用时，合成任务可在执行前直接失败。
    task = read_json(CONTRACT / "examples/valid/task--failed-before-run.json")
    accepted = {**example_events[0], "analysis_task_id": task["analysis_task_id"]}
    failed = {**accepted, "sequence": 2, "state": "failed"}
    for event in (accepted, failed):
        validators["event"].validate(event)
    validate_task_run_history(task, [accepted, failed])


def test_failed_after_run_cannot_omit_summary(example_events, validators):
    # MOCK(AG-M01): 在第一次合成运行失败后，构造缺少摘要的失败快照。
    task = read_json(CONTRACT / "examples/valid/task--failed-before-run.json")
    first_finish = next(index for index, event in enumerate(example_events) if event["type"] == "run_finished")
    events = [{**event, "analysis_task_id": task["analysis_task_id"]} for event in example_events[:first_finish + 1]]
    events.append({**events[0], "sequence": len(events) + 1, "state": "failed"})
    validators["task"].validate(task)
    with pytest.raises(AssertionError, match="已开始运行的任务必须带 latest_run"):
        validate_task_run_history(task, events)


@pytest.mark.parametrize("field", ["analysis_run_id", "attempt", "state"])
def test_task_summary_must_match_retry_events(example_events, example_succeeded_task, field):
    task = example_succeeded_task
    first_finish = next(event["payload"] for event in example_events if event["type"] == "run_finished")
    task["latest_run"][field] = first_finish[field]
    with pytest.raises(AssertionError, match=re.escape(f"latest_run.{field} 与最近运行事件不一致")):
        validate_task_run_history(task, example_events)


def test_invalid_event_history_coverage():
    assert {path.stem.split("--")[1] for path in INVALID_EVENT_HISTORIES} == EVENT_HISTORY_ERRORS.keys()


@pytest.mark.parametrize("path", INVALID_EVENT_HISTORIES, ids=lambda path: path.stem)
def test_invalid_event_histories(path, validators):
    events = read_json(path)
    for event in events:
        validators["event"].validate(event)
    reason = EVENT_HISTORY_ERRORS[path.stem.split("--")[1]]
    with pytest.raises(AssertionError, match=re.escape(reason)):
        validate_event_history(events)


@pytest.mark.parametrize(("event_type", "field", "value", "rule"), [
    ("run_started", "attempt", 0, "minimum"),
    ("run_finished", "attempt", 1.5, "type"),
    ("run_finished", "state", "running", "enum"),
])
def test_run_event_payload_constraints(example_events, validators, event_type, field, value, rule):
    event = next(event for event in example_events if event["type"] == event_type)
    event["payload"][field] = value
    with pytest.raises(ValidationError) as failure:
        validators["event"].validate(event)
    assert tuple(failure.value.absolute_path) == ("payload", field)
    assert failure.value.validator == rule


def test_run_finish_must_match_start_attempt(example_events, validators):
    last_finish = next(event for event in reversed(example_events) if event["type"] == "run_finished")
    last_finish["payload"]["attempt"] -= 1
    validators["event"].validate(last_finish)
    with pytest.raises(AssertionError, match="run_finished 的 attempt 与进行中的运行不一致"):
        validate_event_history(example_events)


def test_event_history_rejects_gap(example_events, validators):
    del example_events[1]
    for event in example_events:
        validators["event"].validate(event)
    with pytest.raises(AssertionError, match="事件编号存在缺口"):
        validate_event_history(example_events)


def test_event_history_rejects_zero_start(example_events):
    example_events[0]["sequence"] = 0
    with pytest.raises(AssertionError, match="事件序号必须从 1 开始"):
        validate_event_history(example_events)


def test_event_history_rejects_transition_after_terminal(example_events, validators):
    last_event = example_events[-1]
    next_event = {**last_event, "state": "running", "sequence": last_event["sequence"] + 1}
    validators["event"].validate(next_event)
    with pytest.raises(AssertionError, match="非法状态迁移 succeeded → running"):
        validate_event_history([*example_events, next_event])


def validate_manifest_profile(manifest, profile):
    provenance = manifest["provenance"]["kind"]
    assert provenance == profile["provenance_kind"], "provenance.kind 与 Profile 登记不一致"
    if profile["profile_id"] == "freestyle.basic":
        assert manifest["engine_build"].startswith(profile["engine_build_prefix"]), "自由泳构建前缀错误"
    if provenance == "mock":
        prefix = profile["engine_build_prefix"]
        assert manifest["engine_build"].startswith(prefix), f"Mock engine_build 必须以登记前缀 {prefix} 开头"


def validate_task_semantics(task, profiles):
    assert task.get("rerun_of_task_id") != task["analysis_task_id"], "rerun_of_task_id 不得指向自身"
    if run := task.get("latest_run"):
        entry = profiles[profile_key(task["analysis_profile"])]
        validate_manifest_profile(run["version_manifest"], entry)


def validate_result_semantics(result, profiles):
    entry = profiles[profile_key(result["analysis_profile"])]
    validate_manifest_profile(result["version_manifest"], entry)
    unregistered = {metric["metric_key"] for metric in result["metrics"]} - set(entry["metric_keys"])
    assert not unregistered, f"指标键未登记: {', '.join(sorted(unregistered))}"
    if entry["profile_id"] == "freestyle.basic":
        assert len(result["metrics"]) == len(FREESTYLE_UNITS)
        assert {m["metric_key"] for m in result["metrics"]} == set(FREESTYLE_UNITS)
        for metric in result["metrics"]:
            key = metric["metric_key"]
            assert metric["unit"] == FREESTYLE_UNITS[key], "自由泳单位错误"
            if key in ("freestyle.speed", "freestyle.stroke_length"):
                assert metric["availability"] == "unavailable"
                assert metric["reason_code"] == "uncalibrated" and "value" not in metric
    for diagnostic in result["diagnostics"]:
        if diagnostic["confidence"] < entry["diagnostic_review_threshold"]:
            assert diagnostic["review_state"] == "needs_review", "低置信度诊断必须标为 needs_review"
    for evidence in result["evidence"]:
        if evidence["kind"] == "time_range":
            assert evidence["end_ms"] >= evidence["start_ms"], "time_range 的 end_ms 不得早于 start_ms"


def test_example_tasks_and_results(profiles):
    # MOCK(AG-M01): 用已登记的合成 Profile 验证来源、指标和复核阈值。
    tasks_by_id = defaultdict(list)
    for path in VALID:
        if not path.name.startswith("task--"):
            continue
        task = read_json(path)
        validate_task_semantics(task, profiles)
        tasks_by_id[task["analysis_task_id"]].append(task)

    for tasks in tasks_by_id.values():
        for task in tasks:
            if original := task.get("rerun_of_task_id"):
                assert any(old["state"] == "succeeded" for old in tasks_by_id[original])

    for path in VALID:
        if not path.name.startswith("result--"):
            continue
        result = read_json(path)
        validate_result_semantics(result, profiles)
        related = tasks_by_id[result["analysis_task_id"]]
        assert any(
            task["state"] == "succeeded"
            and task["input"] == result["input"]
            and task["analysis_profile"] == result["analysis_profile"]
            and task["latest_run"]["version_manifest"] == result["version_manifest"]
            for task in related
        )


@pytest.fixture
def example_succeeded_task():
    # MOCK(AG-M01): 复用合成 Profile 的成功任务进行内存变异。
    return read_json(CONTRACT / "examples/valid/task--succeeded.json")


def test_task_semantics_rejects_self_rerun(example_succeeded_task, validators, profiles):
    task = example_succeeded_task
    task["rerun_of_task_id"] = task["analysis_task_id"]
    validators["task"].validate(task)
    with pytest.raises(AssertionError, match="rerun_of_task_id 不得指向自身"):
        validate_task_semantics(task, profiles)


def test_run_semantics_rejects_bad_engine_build(example_succeeded_task, validators, profiles):
    task = example_succeeded_task
    task["latest_run"]["version_manifest"]["engine_build"] = "engine/1.0.0"
    validators["task"].validate(task)
    with pytest.raises(AssertionError, match="Mock engine_build 必须以登记前缀 mock- 开头"):
        validate_task_semantics(task, profiles)


@pytest.mark.parametrize(("location", "value", "reason"), [
    (("version_manifest", "provenance", "kind"), "engine", "provenance.kind 与 Profile 登记不一致"),
    (("diagnostics", 0, "review_state"), "auto_confirmed", "低置信度诊断必须标为 needs_review"),
    (("metrics", 0, "metric_key"), "swim.stroke_rate", "指标键未登记: swim.stroke_rate"),
    (("evidence", 0, "end_ms"), 0, "time_range 的 end_ms 不得早于 start_ms"),
    (("version_manifest", "engine_build"), "engine/1.0.0", "Mock engine_build 必须以登记前缀 mock- 开头"),
], ids=["engine-provenance", "low-confidence", "unregistered-metric", "reversed-time-range", "engine-build-prefix"])
def test_result_semantics_rejects_invalid_variants(validators, profiles, location, value, reason):
    # MOCK(AG-M01): 复用合成结果，逐一验证语义规则的失败路径。
    result = read_json(CONTRACT / "examples/valid/result--mock-success.json")
    target = result
    for key in location[:-1]:
        target = target[key]
    target[location[-1]] = value
    validators["result"].validate(result)
    with pytest.raises(AssertionError, match=re.escape(reason)):
        validate_result_semantics(result, profiles)


@pytest.mark.parametrize("key", ["site_id", "session_id", "edge_node_id", "device_id"])
def test_personal_extension_rejects_venue_key_inside_array(key, validators):
    # MOCK(AG-M02): 复用个人归属尚待审批的输入夹具。
    snapshot = read_json(CONTRACT / "examples/valid/input-snapshot--personal-upload.json")
    snapshot["extensions"] = {"zhiyong.context": [{"refs": {key: "reference"}}]}
    with pytest.raises(ValidationError, match=key) as failure:
        validators["input-snapshot"].validate(snapshot)
    assert list(failure.value.absolute_path) == ["extensions", "zhiyong.context", 0, "refs"]


@pytest.mark.parametrize("state", ["accepted", "queued", "failed", "cancelled"])
def test_task_without_run_accepts_explicit_null(state, validators):
    # MOCK(AG-M01): 复用不同阶段的合成任务夹具。
    name = "failed-before-run" if state == "failed" else state
    task = read_json(CONTRACT / f"examples/valid/task--{name}.json")
    task["latest_run"] = None
    validators["task"].validate(task)


def repository_text_files(root):
    for directory, subdirs, files in os.walk(root):
        parent = Path(directory)
        # 根 var/ 是 Git 忽略的本地运行数据目录。
        if parent == root and "var" in subdirs:
            subdirs.remove("var")
        subdirs[:] = sorted(
            name for name in subdirs
            if name not in IGNORED_DIRS and not (parent / name / "pyvenv.cfg").is_file()
        )
        for name in sorted(files):
            path = parent / name
            if not path.is_symlink() and path.is_file():
                with path.open("rb") as stream:
                    sample = stream.read(8192)
                    if b"\0" in sample:
                        continue
                    stream.seek(0)
                    markers = {match.decode("ascii") for line in stream for match in MOCK_MARKER.findall(line)}
                yield path.relative_to(root), markers


def check_mock_tracking(root, document, registry_validator):
    registry_validator.validate(document)
    entries = document["placeholders"]
    by_id = {entry["id"]: entry for entry in entries}
    assert len(by_id) == len(entries), "重复登记 ID"
    for entry in entries:
        for file in entry["example_files"]:
            path = root / file
            assert path.is_file() and path.resolve().is_relative_to(root.resolve()), f"example_files 路径不存在或越界: {file}"
    for path, markers in repository_text_files(root):
        for marker in sorted(markers):
            assert marker in by_id, f"未登记 ID {marker}: {path}"
            entry = by_id[marker]
            historical = path.parts[:2] == ("openspec", "changes") or path == REGISTER_GUIDE
            # 已合入的按需同步报告原文引用了当时的代码标记。只认可冻结版本的这一项。
            if marker == "AG-M10" and path == Path("docs/verification/on-demand-media-sync-boundary-apply.md"):
                historical = sha256((root / path).read_bytes()).hexdigest() == (
                    "d8eebc570b2b904b9173c53081afd98fb24f2a72d51fab8529db8f583bd21ca4"
                )
            if entry["status"] == "replaced" and not historical:
                assert any(path.is_relative_to(prefix) for prefix in entry.get("retained_test_paths", [])), (
                    f"已替换 ID {marker} 残留: {path}"
                )


def test_repository_mock_tracking(validators):
    check_mock_tracking(ROOT, read_json(CONTRACT / "placeholders.json"), validators["placeholders"])


@pytest.mark.parametrize("field", ["replacement", "exit_criteria", "follow_up"])
def test_mock_open_entry_requires_follow_up(tmp_path, validators, field):
    # MOCK(AG-M01): 复制登记条目，在临时目录验证门禁的失败路径。
    document = read_json(CONTRACT / "placeholders.json")
    entry = document["placeholders"][0]
    del entry[field]
    with pytest.raises(ValidationError, match=field):
        check_mock_tracking(tmp_path, document, validators["placeholders"])


@pytest.mark.parametrize(("case", "message"), [
    ("unknown-id", "未登记 ID AG-M99"),
    ("replaced-marker", "已替换 ID AG-M01 残留"),
    ("missing-example", "example_files 路径不存在"),
])
def test_mock_tracking_rejects_bad_repository(tmp_path, validators, case, message):
    # MOCK(AG-M01): 用临时文件验证扫描违规会失败。
    document = read_json(CONTRACT / "placeholders.json")
    entry = document["placeholders"][0]
    document["placeholders"] = [entry]
    entry["example_files"] = []
    if case == "missing-example":
        entry["example_files"].append("examples/missing.json")
    else:
        marker_id = "AG-M99" if case == "unknown-id" else entry["id"]
        if case == "replaced-marker":
            entry["status"] = "replaced"
        (tmp_path / "consumer.py").write_text(f"# MOCK({marker_id}): 门禁负向用例\n", encoding="utf-8")
    with pytest.raises(AssertionError, match=message):
        check_mock_tracking(tmp_path, document, validators["placeholders"])


def test_mock_tracking_allows_replaced_markers_in_history(tmp_path, validators):
    # MOCK(AG-M01): 归档和登记表说明保留真实的跟进历史。
    document = read_json(CONTRACT / "placeholders.json")
    entry = document["placeholders"][0]
    document["placeholders"] = [entry]
    entry["example_files"] = []
    entry["status"] = "replaced"
    for relative in (Path("openspec/changes/archive/example/design.md"), REGISTER_GUIDE):
        path = tmp_path / relative
        path.parent.mkdir(parents=True)
        path.write_text(f"MOCK({entry['id']})\n", encoding="utf-8")
    check_mock_tracking(tmp_path, document, validators["placeholders"])


@pytest.fixture
def replaced_workbench_registration():
    document = read_json(CONTRACT / "placeholders.json")
    entry = next(item for item in document["placeholders"] if item["id"] == "AG-M03")
    entry["status"] = "replaced"
    document["placeholders"] = [entry]
    return document


def test_replaced_mock_allows_registered_test_directory(tmp_path, validators, replaced_workbench_registration):
    marker = replaced_workbench_registration["placeholders"][0]["id"]
    path = tmp_path / "apps/personal-workbench/tests/fixtures/gateway.py"
    path.parent.mkdir(parents=True)
    path.write_text(f"# MOCK({marker}): 保留的测试夹具\n", encoding="utf-8")
    check_mock_tracking(tmp_path, replaced_workbench_registration, validators["placeholders"])


@pytest.mark.parametrize("directory", ["src", "tests-backup", "other/tests"])
def test_replaced_mock_rejects_paths_outside_registered_directory(
    tmp_path, validators, replaced_workbench_registration, directory
):
    marker = replaced_workbench_registration["placeholders"][0]["id"]
    path = tmp_path / "apps/personal-workbench" / directory / "gateway.py"
    path.parent.mkdir(parents=True)
    path.write_text(f"# MOCK({marker}): 目录校验反例\n", encoding="utf-8")
    with pytest.raises(AssertionError, match=f"已替换 ID {marker} 残留"):
        check_mock_tracking(tmp_path, replaced_workbench_registration, validators["placeholders"])


@pytest.mark.parametrize("prefix", [
    "apps/personal-workbench/src/",
    "apps/personal-workbench/tests-backup/",
    "/apps/personal-workbench/tests/",
    "apps/personal-workbench/tests/../src/",
])
def test_retained_mock_path_requires_relative_tests_directory(validators, replaced_workbench_registration, prefix):
    replaced_workbench_registration["placeholders"][0]["retained_test_paths"] = [prefix]
    with pytest.raises(ValidationError) as failure:
        validators["placeholders"].validate(replaced_workbench_registration)
    assert tuple(failure.value.absolute_path) == ("placeholders", 0, "retained_test_paths", 0)
    assert failure.value.validator == "pattern"


FREESTYLE_UNITS = {
    "freestyle.cycle_rate": "{cycle}.min-1",
    "freestyle.left_elbow_mean": "deg",
    "freestyle.right_elbow_mean": "deg",
    "freestyle.left_knee_mean": "deg",
    "freestyle.right_knee_mean": "deg",
    "freestyle.speed": "m.s-1",
    "freestyle.stroke_length": "m",
}


def test_freestyle_registration(profiles):
    entry = profiles["freestyle.basic", 1]
    assert set(entry["metric_keys"]) == set(FREESTYLE_UNITS)
    assert entry["engine_build_prefix"] == "freestyle-"
    assert entry["diagnostic_review_threshold"] == 0.80
    assert entry["provenance_kind"] == "engine"
    assert profiles["mock.synthetic", 1]["provenance_kind"] == "mock"
    schema = validator(entry["parameters_schema"])
    for bad in ({}, {"stroke": "freestyle"}, {"view": "side"},
                {"stroke": "back", "view": "side"},
                {"stroke": "freestyle", "view": "side", "extra": 1}):
        assert not schema.is_valid(bad)


@pytest.mark.parametrize("case", ["unit", "source", "build", "threshold", "speed", "key"])
def test_freestyle_semantic_errors(profiles, case):
    # MOCK(AG-M12): 本地构造的契约样例，不是实际运行。
    result = read_json(CONTRACT / "examples/valid/result--freestyle.json")
    manifest = result["version_manifest"]
    diagnostic = result["diagnostics"][0]
    diagnostic["review_state"] = "auto_confirmed"
    for confidence in (0.80, 0.81):
        diagnostic["confidence"] = confidence
        validate_result_semantics(result, profiles)
    if case == "unit":
        result["metrics"][0]["unit"] = "deg"
    elif case == "source":
        manifest["provenance"]["kind"] = "mock"
    elif case == "build":
        manifest["engine_build"] = "mock-test"
    elif case == "threshold":
        diagnostic["confidence"] = 0.79
    elif case == "speed":
        result["metrics"][-2]["reason_code"] = "unknown"
    else:
        result["metrics"][0]["metric_key"] = "freestyle.unknown"
    with pytest.raises(AssertionError):
        validate_result_semantics(result, profiles)


def test_m10_history_cannot_hide_new_markers(tmp_path, validators):
    path = Path("docs/verification/on-demand-media-sync-boundary-apply.md")
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    original = (ROOT / path).read_bytes()
    target.write_bytes(original)
    document = read_json(CONTRACT / "placeholders.json")
    item = next(item for item in document["placeholders"] if item["id"] == "AG-M10")
    assert item["status"] == "replaced"
    document["placeholders"] = [item]
    check_mock_tracking(tmp_path, document, validators["placeholders"])
    target.write_bytes(original + original)
    with pytest.raises(AssertionError, match="已替换 ID AG-M10 残留"):
        check_mock_tracking(tmp_path, document, validators["placeholders"])


@pytest.mark.parametrize("key", ["url", "credentials", "path", "raw_frame", "name"])
def test_freestyle_report_closed(validators, key):
    # MOCK(AG-M12): 报告样例仅验证数据形状。
    report = read_json(CONTRACT / "examples/valid/report-data--freestyle.json")
    validators["report-data"].validate(report)
    for field in ("confirmation_state", "review_state", "publication_state"):
        assert not validators["report-data"].is_valid({**report, field: "approved"})
    report["annotation_ref"][key] = "forbidden"
    assert not validators["report-data"].is_valid(report)


def test_cloud_model_notice():
    from swimplatform.report_body import BASELINE, derive

    assert BASELINE == read_json(ROOT / "configs/public_pose_baseline.json")["official_reference"]["onnx_file_sha256"]
    result = read_json(CONTRACT / "examples/valid/result--freestyle.json")
    receipt = read_json(CONTRACT / "examples/valid/result-receipt--mock.json")
    source = read_json(CONTRACT / "examples/valid/input-snapshot--venue-single-media.json")["source"]
    result["version_manifest"]["models"][0]["sha256"] = BASELINE
    assert derive(result, receipt, result["input"], source)["model_notice"] == "临时基线模型（AG-M11）"
