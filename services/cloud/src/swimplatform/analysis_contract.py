"""仅从已安装包解析 AnalysisGateway v1 引用。"""
import json
from importlib.resources import files

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

ROOT = files("swimplatform").joinpath("gateway_v1")
SCHEMAS = {p.name: json.loads(p.read_bytes()) for p in ROOT.iterdir() if p.name.endswith(".schema.json")}
PROFILES = json.loads(ROOT.joinpath("profiles.json").read_bytes())
REGISTRY = Registry().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()
)


def validate(name, instance, pointer=""):
    ref = SCHEMAS[name + ".schema.json"]["$id"] + pointer
    Draft202012Validator({"$ref": ref}, registry=REGISTRY,
                         format_checker=FormatChecker(["uuid", "date-time"])).validate(instance)


validate("profiles", PROFILES)
