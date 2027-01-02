import pytest
from fastapi import APIRouter, FastAPI
from starlette.routing import Mount
from swimplatform.config import Settings
from swimplatform.main import create_app

WRITE_METHODS = {"POST", "PUT", "PATCH"}


def analysis_result_write_routes(routes, prefix=""):
    for route in routes:
        if isinstance(route, Mount):
            yield from analysis_result_write_routes(route.routes, prefix + route.path)
            continue
        methods = WRITE_METHODS.intersection(getattr(route, "methods", None) or ())
        if methods:
            path = prefix + route.path
            if any(keyword in path.lower() for keyword in ("analysis", "result")):
                yield path, sorted(methods)


def test_analysis_writes():
    app = create_app(Settings(database_url="sqlite://"))
    doc = app.openapi()
    # 只允许媒体登记、任务创建、取消、运行事实、停止确认、运行前失败和结果接纳。
    allowed = {
        "registerEdgeCaptureMediaDescriptor",
        "createAnalysisTask",
        "requestAnalysisTaskCancellation",
        "appendEdgeAnalysisEvent",
        "confirmEdgeAnalysisCancellation",
        "reportEdgeAnalysisTaskFailure",
        "submitEdgeAnalysisResult",
        "publishAnalysisReport",
        "withdrawAnalysisReport",
    }
    writes = [
        doc["paths"][path][method.lower()]
        for path, methods in analysis_result_write_routes(app.routes)
        for method in methods
    ]
    assert len(writes) == len(allowed)
    assert {op["operationId"] for op in writes} == allowed

    # 同时追踪任意路径下通过组合 Schema 间接接收结果的操作。
    def accepts(value, seen):
        if isinstance(value, list):
            return any(accepts(item, seen) for item in value)
        if not isinstance(value, dict):
            return False
        ref = value.get("$ref")
        if ref and ref not in seen:
            seen.add(ref)
            target = doc
            for name in ref.removeprefix("#/").split("/"):
                target = target[name]
            if accepts(target, seen):
                return True
        if {"analysis_task_id", "metrics", "version_manifest", "quality_gate"} <= set(
            value.get("properties", {})
        ):
            return True
        return any(accepts(item, seen) for item in value.values())

    assert [
        op["operationId"]
        for path in doc["paths"].values()
        for method, op in path.items()
        if method.upper() in WRITE_METHODS and accepts(op.get("requestBody"), set())
    ] == ["submitEdgeAnalysisResult"]
    for op in writes:
        body = op["requestBody"]["content"]["application/json"]["schema"]
        result = op["operationId"] == "submitEdgeAnalysisResult"
        assert (
            body.get("$ref") == "#/components/schemas/Gateway_result-submission"
        ) == result
        if result:
            assert op["security"] == [{"EdgeCredential": []}]
            assert (
                doc["components"]["schemas"]["Gateway_result-submission"]["properties"][
                    "result"
                ]["$ref"]
                == "#/components/schemas/Gateway_result"
            )


@pytest.mark.parametrize(
    ("mount_path", "route_path"),
    [("/verification", "/result"), ("/analysis", "/verification")],
)
def test_guard_detects_mounted_analysis_result_write_routes(mount_path, route_path):
    router = APIRouter(prefix="/v1")

    @router.post(route_path)
    def submit():
        return {"fixture": True}

    child = FastAPI()
    child.include_router(router)
    parent = FastAPI()
    parent.mount(mount_path, child)
    app = FastAPI()
    app.mount("/nested", parent)

    assert list(analysis_result_write_routes(app.routes)) == [
        (f"/nested{mount_path}/v1{route_path}", ["POST"]),
    ]
