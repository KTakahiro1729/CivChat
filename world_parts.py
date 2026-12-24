"""Structural segmentation of a world state for checkpoint storage.

Yields byte parts whose concatenation is a JSON serialization of the state.
Containers whose serialized size reaches SPLIT are opened so that each entry
becomes its own part sequence; unchanged entries then produce identical chunk
sequences across checkpoints and are reused by the content-addressed store.
"""
from fast_storage import dumps

SPLIT = 256 * 1024


def _key_bytes(k):
    """Serialize a dict key the way a whole-dict JSON dump does.

    JSON object keys are strings; the whole-dict path (fast_storage.dumps)
    converts non-string keys, so the split path must do the same. Emitting
    dumps(k) verbatim turned an integer key into a bare number and produced
    a checkpoint no JSON reader can load (E-08).
    """
    if isinstance(k, str):
        return dumps(k)
    if k is True:
        return b'"true"'
    if k is False:
        return b'"false"'
    if k is None:
        return b'"null"'
    return dumps(str(k))


def parts(obj):
    raw = dumps(obj)
    if isinstance(obj, dict) and len(raw) >= SPLIT:
        yield b'{'
        for i, (k, v) in enumerate(obj.items()):
            if i:
                yield b','
            yield _key_bytes(k) + b':'
            yield from parts(v)
        yield b'}'
    elif isinstance(obj, list) and len(raw) >= SPLIT:
        yield b'['
        for i, v in enumerate(obj):
            if i:
                yield b','
            yield from parts(v)
        yield b']'
    else:
        yield raw
