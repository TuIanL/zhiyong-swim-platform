# MOCK(AG-M05): Cloud 结果写入尚未实现；实施 Change 须以鉴权矩阵测试替换本守卫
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


def test_cloud_has_no_analysis_result_write_routes():
    app = create_app(Settings(database_url="sqlite://"))
    offending_routes = list(analysis_result_write_routes(app.routes))
    # 唯一例外只登记媒体属性，封闭请求拒绝结果。
    assert offending_routes == [("/api/v1/edge/analysis/captures/{capture_id}/media-descriptor", ["PUT"])], f"Cloud 已暴露分析或结果写入路由：{offending_routes}"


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
