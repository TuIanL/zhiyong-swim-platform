"""AnalysisGateway 的 RFC 8785 字节与严格 JSON 入口。"""
import json
import math
from decimal import Decimal


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("重复键")
    return obj


def _number(value):
    if isinstance(value, int):
        if abs(value) >= 2**53:
            raise ValueError("整数越界")
        return str(value)
    if not math.isfinite(value):
        raise ValueError("非有限数")
    if not value:
        return "0"
    # repr 给出 binary64 最短往返数字，按 ECMAScript 阈值重排小数点。
    digits = repr(value)
    if 1e-6 <= abs(value) < 1e21:
        return format(Decimal(digits), "f").removesuffix(".0")
    mantissa, exponent = digits.split("e")
    return f"{mantissa}e{int(exponent):+d}"


def _encode(value):
    if isinstance(value, dict):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(_encode(k) + ":" + _encode(value[k]) for k in keys) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(_encode, value)) + "]"
    if type(value) in (int, float):
        return _number(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def canonicalize(value):
    return _encode(value).encode("utf-8")


def parse(raw: bytes):
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    canonicalize(value)  # 同时拒绝非有限数、越界整数、孤立代理码点。
    return value
