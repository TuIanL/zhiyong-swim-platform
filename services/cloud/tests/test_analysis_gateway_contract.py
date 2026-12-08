"""AnalysisGateway v1 离线契约检查。"""

import json
import os
import re
from collections import defaultdict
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

# 文件名的后缀声明失败原因。校验位置、规则及被拒绝的字段，避免接受无关失败。
EXPECTED_SCHEMA_ERRORS = {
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
    "with-url": (("evidence", 0), "additionalProperties", "url"),
    "with-path": (("report_data_ref",), "additionalProperties", "path"),
    "failed-without-error": ((), "required", "error"),
}
PROFILE_ERRORS = {"unknown-profile", "bad-parameters"}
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
        assert set(registry["error_codes"]) == set(error_schema["properties"]["code"]["enum"])


@pytest.mark.parametrize("path", VALID, ids=lambda path: path.stem)
def test_valid_example(path, validators, profiles):
    kind = path.stem.split("--")[0]
    document = read_json(path)
    validators[kind].validate(document)
    if "analysis_profile" in document:
        assert not profile_errors(document, profiles)


def test_invalid_example_coverage():
    assert {path.stem.split("--")[1] for path in INVALID} >= EXPECTED_SCHEMA_ERRORS.keys() | PROFILE_ERRORS


@pytest.mark.parametrize("path", INVALID, ids=lambda path: path.stem)
def test_invalid_example(path, validators, profiles):
    kind, reason = path.stem.split("--", 1)
    document = read_json(path)
    errors = list(validators[kind].iter_errors(document))
    if reason in PROFILE_ERRORS:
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
    assert events[0].get("state") == "accepted"
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1)), "事件编号存在缺口"
    transitions = [event["state"] for event in events if event["type"] == "state_changed"]
    for old, new in zip(transitions, transitions[1:]):
        assert new in TRANSITIONS[old], f"非法状态迁移 {old} → {new}"
    assert transitions[-1] in {"succeeded", "failed", "cancelled"}, "样例须包含完整生命周期"


def test_example_event_histories():
    events_by_task = defaultdict(list)
    for path in VALID:
        if path.name.startswith("event--"):
            event = read_json(path)
            events_by_task[event["analysis_task_id"]].append(event)
    assert events_by_task
    for events in events_by_task.values():
        validate_event_history(events)


def test_example_tasks_and_results(profiles):
    # MOCK(AG-M01): 用已登记的合成 Profile 验证来源、指标和复核阈值。
    tasks_by_id = defaultdict(list)
    for path in VALID:
        if not path.name.startswith("task--"):
            continue
        task = read_json(path)
        task_id = task["analysis_task_id"]
        assert task.get("rerun_of_task_id") != task_id
        tasks_by_id[task_id].append(task)
        if run := task.get("latest_run"):
            entry = profiles[profile_key(task["analysis_profile"])]
            assert run["version_manifest"]["provenance"]["kind"] == entry["provenance_kind"]

    for tasks in tasks_by_id.values():
        for task in tasks:
            if original := task.get("rerun_of_task_id"):
                assert any(old["state"] == "succeeded" for old in tasks_by_id[original])

    for path in VALID:
        if not path.name.startswith("result--"):
            continue
        result = read_json(path)
        related = tasks_by_id[result["analysis_task_id"]]
        assert any(
            task["state"] == "succeeded"
            and task["input"] == result["input"]
            and task["analysis_profile"] == result["analysis_profile"]
            and task["latest_run"]["version_manifest"] == result["version_manifest"]
            for task in related
        )
        entry = profiles[profile_key(result["analysis_profile"])]
        assert result["version_manifest"]["provenance"]["kind"] == entry["provenance_kind"]
        assert {metric["metric_key"] for metric in result["metrics"]} <= set(entry["metric_keys"])
        for diagnostic in result["diagnostics"]:
            if diagnostic["confidence"] < entry["diagnostic_review_threshold"]:
                assert diagnostic["review_state"] == "needs_review"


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
            historical = path.parts[:2] == ("openspec", "changes") or path == REGISTER_GUIDE
            assert historical or by_id[marker]["status"] != "replaced", f"已替换 ID {marker} 残留: {path}"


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
