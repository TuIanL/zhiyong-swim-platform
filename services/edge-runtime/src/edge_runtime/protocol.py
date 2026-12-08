import json
import re
from datetime import datetime, timezone
from uuid import UUID

from .db import canonical

MAX_INTEGER = 2 ** 53 - 1
ASSIGNED = "training_task.assigned"
CANCELLED = "training_task.cancelled"
ACCEPTED = "training_task.accepted"
CAPTURED = "capture.recorded"
FINISHED = "training_task.finished"
SCOPE_FIELDS = ("tenant_id", "site_id", "edge_node_id")
IDS = ("event_id", *SCOPE_FIELDS, "session_id", "task_id", "assignment_id")
FIELDS = {*IDS, "type", "schema_version", "task_version", "sequence", "occurred_at", "payload"}
TIME_PATTERN = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)\Z")


class ContractError(ValueError):
    pass


def integer(value, minimum=1):
    if type(value) is not int or not minimum <= value <= MAX_INTEGER:
        raise ContractError("invalid_integer")
    return value


def uuid_value(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError
    except (ValueError, AttributeError):
        raise ContractError("invalid_uuid") from None
    return value


def utc_value(value):
    if not isinstance(value, str) or not TIME_PATTERN.fullmatch(value):
        raise ContractError("invalid_utc")
    try:
        offset = value[-5:] if value[-1] != "Z" else "00:00"
        if int(offset[:2]) >= 24 or int(offset[-2:]) >= 60:
            raise ValueError
        result = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        return result.replace(tzinfo=None).isoformat().rstrip("0").rstrip(".") + "Z" if result.microsecond else result.replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    except (ValueError, OverflowError):
        raise ContractError("invalid_utc") from None


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ContractError("duplicate_key")
        result[key] = value
    return result


def invalid_constant(_):
    raise ContractError("invalid_json_number")


def parse(raw):
    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError, OverflowError):
        raise ContractError("invalid_json") from None


def page(raw, after, active):
    """Return exact command JSON values for byte limits and strict per-command decoding."""
    integer(after, 0)
    if type(raw) is not bytes or len(raw) > 512 * 1024:
        raise ContractError("page_size")
    try:
        text = raw.decode("utf-8")
        decoder = json.JSONDecoder(object_pairs_hook=lambda items: items, parse_constant=invalid_constant)
        def space(index):
            while index < len(text) and text[index] in " \t\r\n":
                index += 1
            return index

        index = space(0)
        if text[index] != "{":
            raise ContractError("page_object")
        index = space(index + 1)
        fields, commands, sequences = {}, [], []
        while True:
            key, index = decoder.raw_decode(text, index)
            if not isinstance(key, str) or key in fields or key not in {"commands", "through", "next_after"}:
                raise ContractError("page_fields")
            index = space(index)
            if text[index] != ":":
                raise ContractError("page_fields")
            index = space(index + 1)
            if key == "commands":
                if text[index] != "[":
                    raise ContractError("page_commands")
                index = space(index + 1)
                if text[index] != "]":
                    while True:
                        value, end = decoder.raw_decode(text, index)
                        if text[index] != "{":
                            raise ContractError("command_object")
                        seq = [v for k, v in value if k == "sequence"]
                        if len(seq) != 1:
                            raise ContractError("page_sequence")
                        sequences.append(integer(seq[0]))
                        commands.append(text[index:end].encode("utf-8"))
                        if len(commands) > 50:
                            raise ContractError("page_count")
                        index = space(end)
                        if text[index] != ",":
                            break
                        index = space(index + 1)
                if text[index] != "]":
                    raise ContractError("page_commands")
                fields[key] = True
                index += 1
            else:
                fields[key], index = decoder.raw_decode(text, index)
            index = space(index)
            if text[index] == "}":
                break
            if text[index] != ",":
                raise ContractError("page_fields")
            index = space(index + 1)
        if space(index + 1) != len(text) or set(fields) != {"commands", "through", "next_after"}:
            raise ContractError("page_fields")
    except (ValueError, IndexError, RecursionError, UnicodeError) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError("page_json") from None

    through, tail = integer(fields["through"], 0), integer(fields["next_after"], 0)
    if through < after or (active is not None and through != active) or not after <= tail <= through:
        raise ContractError("page_cursor")
    if sequences != list(range(after + 1, after + len(sequences) + 1)) or tail != after + len(sequences):
        raise ContractError("page_sequence")
    return through, commands


def capture_payload(payload):
    keys = {"capture_id", "device_id"}
    if not isinstance(payload, dict) or not keys <= payload.keys() <= keys | {"captured_at_utc", "device_observed_at_raw"}:
        raise ContractError("capture_fields")
    result = {key: uuid_value(payload[key]) for key in keys}
    if "captured_at_utc" in payload:
        result["captured_at_utc"] = utc_value(payload["captured_at_utc"])
    if "device_observed_at_raw" in payload:
        original = payload["device_observed_at_raw"]
        if not isinstance(original, str) or len(original) > 64:
            raise ContractError("capture_device_time")
        try:
            original.encode("utf-8")
        except UnicodeError:
            raise ContractError("capture_device_time") from None
        result["device_observed_at_raw"] = original
    return result


def command_envelope(raw, scope):
    if len(raw) > 8192:
        raise ContractError("command_size")
    value = parse(raw)
    if not isinstance(value, dict) or value.keys() != FIELDS:
        raise ContractError("command_fields")
    if integer(value["schema_version"]) != 1:
        raise ContractError("unsupported_schema")
    for name in IDS:
        uuid_value(value[name])
    if tuple(value[k] for k in SCOPE_FIELDS) != scope:
        raise ContractError("command_scope")
    value["occurred_at"] = utc_value(value["occurred_at"])
    integer(value["sequence"])
    version = integer(value["task_version"])
    payload = value["payload"]
    if value["type"] == ASSIGNED and version == 1 and payload == {"work_kind": "capture_demo"}:
        return value
    if (value["type"] == CANCELLED and version == 2 and isinstance(payload, dict)
            and payload.keys() == {"reason"} and payload["reason"] in ("operator_cancelled", "session_cancelled")):
        return value
    raise ContractError("command_type_or_payload")


def fingerprinted(value):
    raw = canonical(value)
    if len(raw.encode("utf-8")) > 8192:
        raise ContractError("event_size")
    return raw
