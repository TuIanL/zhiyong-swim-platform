"""仅从已安装包解析 AnalysisGateway v1 引用。"""

import json
from importlib.resources import files

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

ROOT = files("swimplatform").joinpath("gateway_v1")
SCHEMAS = {
    p.name: json.loads(p.read_bytes())
    for p in ROOT.iterdir()
    if p.name.endswith(".schema.json")
}
PROFILES = json.loads(ROOT.joinpath("profiles.json").read_bytes())
REGISTRY = Registry().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()
)


def validate(name, instance, pointer=""):
    ref = SCHEMAS[name + ".schema.json"]["$id"] + pointer
    Draft202012Validator(
        {"$ref": ref},
        registry=REGISTRY,
        format_checker=FormatChecker(["uuid", "date-time"]),
    ).validate(instance)


validate("profiles", PROFILES)


def bind_openapi(app):
    """将分析契约的跨文件引用转换成可离线解析的 OpenAPI 组件。"""
    generate = app.openapi
    names = {name: "Gateway_" + name.split(".")[0] for name in SCHEMAS}

    def local(value, current=None):
        if isinstance(value, list):
            return [local(v, current) for v in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            target, _, pointer = value["$ref"].partition("#")
            filename = target.split("/")[-1] or current
            if filename in names:
                value = {
                    **value,
                    "$ref": "#/components/schemas/" + names[filename] + pointer,
                }
        return {
            k: local(v, current)
            for k, v in value.items()
            if k not in ("$id", "$schema")
        }

    def openapi():
        doc = generate()
        schemas = doc["components"]["schemas"]
        if names["common.schema.json"] not in schemas:
            for filename, schema in SCHEMAS.items():
                if filename.startswith(
                    ("profiles.", "placeholders.", "submit-request.")
                ):
                    continue
                schemas[names[filename]] = local(schema, filename)
            for path in doc["paths"]:
                if "/analysis" in path:
                    doc["paths"][path] = local(doc["paths"][path])
        return doc

    app.openapi = openapi
