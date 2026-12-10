# MOCK(AG-M05): Cloud 结果写入尚未实现；实施 Change 须以鉴权矩阵测试替换本守卫
from swimplatform.config import Settings
from swimplatform.main import create_app


def test_cloud_has_no_analysis_result_write_routes():
    app = create_app(Settings(database_url="sqlite://"))
    write_methods = {"POST", "PUT", "PATCH"}
    offending_routes = []
    for route in app.routes:
        methods = write_methods.intersection(getattr(route, "methods", None) or ())
        if methods and any(keyword in route.path.lower() for keyword in ("analysis", "result")):
            offending_routes.append((route.path, sorted(methods)))

    assert not offending_routes, f"Cloud 已暴露分析或结果写入路由：{offending_routes}"
