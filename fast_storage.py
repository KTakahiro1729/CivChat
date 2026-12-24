"""Lossless compact JSON, optional acceleration; standard library fallback."""
import json
import math
try:
    import orjson
except ImportError:
    orjson=None

def _reject_non_finite(obj, default):
    """Raise ValueError if obj holds a NaN or infinite float.

    The standard-library path rejects those values (allow_nan=False), but
    orjson serializes them as null, so whether a checkpoint could be written
    at all depended on which library happened to be installed (E-18). The
    check runs before either serializer so both paths behave identically.
    Objects the serializer would hand to default() are left to it.
    """
    stack = [obj]
    seen = set()
    while stack:
        value = stack.pop()
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError('Out of range float values are not JSON compliant')
        elif isinstance(value, dict):
            if id(value) in seen:
                continue
            seen.add(id(value))
            stack.extend(value.keys())
            stack.extend(value.values())
        elif isinstance(value, (list, tuple)):
            if id(value) in seen:
                continue
            seen.add(id(value))
            stack.extend(value)

def dumps(obj, default=None):
    _reject_non_finite(obj, default)
    if orjson is not None:
        try:
            return orjson.dumps(obj, default=default)
        except (TypeError, ValueError, OverflowError):
            pass
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=default, allow_nan=False).encode("utf-8")

def loads(data):
    # stdlib preserves arbitrary precision integers (orjson may coerce them).
    return json.loads(data)
