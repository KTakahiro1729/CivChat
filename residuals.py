"""Append-only recording layer for residuals.

Simulation code does not read residual_log. Accumulation thresholds are
operational settings for readers and are stored outside the world record.
"""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import warnings


# Durable sidecar for residuals from batches that failed before publication.
# A failed batch never moves LATEST, so these entries cannot live only in the
# discarded in-memory world. play.read absorbs them into residual_log and a
# later successful commit removes the absorbed lines from the sidecar.
FAILED_BATCH_FILE = 'residual_failures.jsonl'


def digest_payload(payload):
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _occurrence_id(material, discriminator):
    encoded = '{}:{}'.format(material, discriminator).encode('utf-8')
    return int.from_bytes(hashlib.sha256(encoded).digest()[:8], 'big')


def _content_material(period, seed, site, kind, ref, reason, payload_digest):
    return json.dumps(
        dict(period=period, seed=seed, site=site, kind=kind, ref=ref,
             reason=reason, payload_digest=payload_digest),
        ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _same_content(entry, material):
    # Stored entries do not carry the seed, so the count compares every
    # field the entry itself records against the same fields of the
    # material (which additionally mixes the seed into the id).
    recorded = json.dumps(
        dict(period=entry.get('period'), site=entry.get('site'),
             kind=entry.get('kind'), ref=entry.get('ref'),
             reason=entry.get('reason'),
             payload_digest=entry.get('payload_digest')),
        ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    wanted = json.loads(material)
    wanted.pop('seed', None)
    return recorded == json.dumps(wanted, ensure_ascii=False,
                                  sort_keys=True, separators=(',', ':'))


def new_entry(w, *, site, kind, ref, reason, payload):
    # occurrence_id distinguishes independent occurrences of otherwise
    # identical residuals: absorb_failed deduplicates on the whole entry,
    # so without it a genuine recurrence from a separate attempt would be
    # silently merged into the first one (B4).
    #
    # The value is derived from the entry's own content plus how many
    # entries with the same content the destination already holds (the
    # world's residual_log for new_entry/append, the sidecar file for
    # record_failed_batch). It never uses a process-wide counter, so
    # running another world first in the same process does not change it,
    # and it does not fall back to the same value after a restart either:
    # a retried attempt is built from a world (or recorded to a sidecar)
    # that already holds the earlier occurrence, which moves the count.
    payload_digest = digest_payload(payload)
    material = _content_material(w['period'], w.get('seed'), site, kind,
                                   deepcopy(ref), reason, payload_digest)
    log = w.get('residual_log', [])
    discriminator = sum(1 for entry in log
                         if isinstance(entry, dict)
                         and _same_content(entry, material))
    used = {entry.get('occurrence_id') for entry in log
            if isinstance(entry, dict)}
    occurrence_id = _occurrence_id(material, discriminator)
    while occurrence_id in used:
        discriminator += 1
        occurrence_id = _occurrence_id(material, discriminator)
    return dict(period=w['period'], site=site, kind=kind, ref=deepcopy(ref),
                reason=reason, payload=deepcopy(payload),
                payload_digest=payload_digest, classified_as=None,
                occurrence_id=occurrence_id)


def append(w, *, site, kind, ref, reason, payload):
    entry = new_entry(w, site=site, kind=kind, ref=ref, reason=reason,
                      payload=payload)
    w.setdefault('residual_log', []).append(entry)
    # Return a copy: the log is append-only, and a caller mutating the
    # returned entry must not rewrite the stored record (B5).
    return deepcopy(entry)


def _canonical(entry):
    return json.dumps(entry, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'))


def _sync_dir(path):
    if not hasattr(os, 'O_DIRECTORY'):
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def failed_path(root):
    return Path(root) / FAILED_BATCH_FILE


def _scan_failed(path):
    """Read the sidecar, separating a torn tail from real corruption.

    Returns (entries, torn_bytes, valid_length, needs_separator):
    - entries: the intact entries, in file order.
    - torn_bytes: number of bytes in a torn final line, or 0. A line is
      torn only when the file does not end with a newline and that final
      line cannot be parsed: that is the shape a crash mid-append leaves.
      Skipping it is reported with a warning, never silently.
    - valid_length: byte offset just past the last intact line, i.e.
      where the file can be truncated to remove a torn tail.
    - needs_separator: the final line is intact but unterminated, so an
      append must first write the missing newline.

    A corrupt line anywhere else, and a corrupt final line that *is*
    terminated by a newline (a completed record, not an interrupted
    write), raises ValueError.
    """
    data = path.read_bytes()
    if not data:
        return [], 0, 0, False
    terminated = data.endswith(b'\n')
    raw_lines = data.split(b'\n')
    if terminated:
        raw_lines.pop()
    offsets = []
    pos = 0
    for raw in raw_lines:
        offsets.append(pos)
        pos += len(raw) + 1
    content = [(off, raw) for off, raw in zip(offsets, raw_lines)
               if raw.strip()]
    out = []
    torn_bytes = 0
    valid_length = len(data)
    needs_separator = False
    for index, (off, raw) in enumerate(content):
        is_last = index == len(content) - 1
        try:
            entry = json.loads(raw.decode('utf-8'))
            if not isinstance(entry, dict):
                raise ValueError('invalid failed-batch residual entry')
        except (ValueError, UnicodeDecodeError):
            if is_last and not terminated:
                # Interrupted write: the line was never completed.
                torn_bytes = len(data) - off
                valid_length = off
                warnings.warn(
                    'residual sidecar {}: skipped a torn final line '
                    '({} bytes) left by an interrupted write'.format(
                        path.name, torn_bytes),
                    UserWarning, stacklevel=3)
                break
            raise ValueError('corrupt failed-batch residual line') from None
        out.append(entry)
    else:
        if not terminated and content:
            needs_separator = True
    return out, torn_bytes, valid_length, needs_separator


def record_failed_batch(root, new_entries):
    """Append residual entries durably without publishing a checkpoint."""
    if not new_entries:
        return 0
    path = failed_path(root)
    existing = []
    needs_separator = False
    if path.is_file():
        # Repair before appending: a torn tail left by an interrupted
        # write is truncated first, so new lines are never glued onto
        # it (which would move the corruption into the middle of the
        # file and make every later read fail). A corrupt line that is
        # not a torn tail raises here, before anything is written.
        existing, torn_bytes, valid_length, needs_separator = \
            _scan_failed(path)
        if torn_bytes:
            with path.open('r+b') as stream:
                stream.truncate(valid_length)
                stream.flush()
                os.fsync(stream.fileno())
            needs_separator = False
    # Give each stored entry an occurrence_id that is not already used
    # in the sidecar or earlier in this batch. Entries are stored as
    # copies; the caller's objects are left unchanged. This is what
    # keeps a retried attempt (for example after a process restart)
    # from reusing the id of the earlier occurrence and being merged
    # with it by absorb_failed's deduplication.
    used = {entry.get('occurrence_id') for entry in existing}
    stored = []
    for entry in new_entries:
        entry = deepcopy(entry)
        if entry.get('occurrence_id') in used:
            material = _canonical(
                {k: v for k, v in entry.items() if k != 'occurrence_id'})
            discriminator = 0
            occurrence_id = _occurrence_id(material, discriminator)
            while occurrence_id in used:
                discriminator += 1
                occurrence_id = _occurrence_id(material, discriminator)
            entry['occurrence_id'] = occurrence_id
        used.add(entry.get('occurrence_id'))
        stored.append(entry)
    with path.open('a', encoding='utf-8') as stream:
        if needs_separator:
            stream.write('\n')
        for entry in stored:
            stream.write(_canonical(entry) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    _sync_dir(path.parent)
    return len(stored)


def failed_entries(root):
    path = failed_path(root)
    if not path.is_file():
        return []
    entries, _torn, _valid, _sep = _scan_failed(path)
    return entries


def absorb_failed(root, w):
    """Copy sidecar entries into the world, deduplicated by exact entry."""
    pending = failed_entries(root)
    if not pending:
        return 0
    existing = {_canonical(entry) for entry in w.get('residual_log', [])}
    added = 0
    for entry in pending:
        if _canonical(entry) in existing:
            continue
        w.setdefault('residual_log', []).append(deepcopy(entry))
        existing.add(_canonical(entry))
        added += 1
    return added


def clear_failed(root, w):
    """Drop sidecar entries that are now durable in the world's log."""
    path = failed_path(root)
    if not path.is_file():
        return 0
    pending = failed_entries(root)
    durable = {_canonical(entry) for entry in w.get('residual_log', [])}
    kept = [entry for entry in pending if _canonical(entry) not in durable]
    removed = len(pending) - len(kept)
    if not removed:
        return 0
    if not kept:
        path.unlink()
        _sync_dir(path.parent)
        return removed
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp',
                               dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            for entry in kept:
                stream.write(_canonical(entry) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    _sync_dir(path.parent)
    return removed


def _verified(entry):
    """Re-check the stored payload digest before handing an entry out (B5)."""
    if entry.get('payload_digest') != digest_payload(entry.get('payload')):
        raise ValueError('residual payload digest mismatch')
    return entry


def entries(w):
    return [deepcopy(_verified(entry)) for entry in w.get('residual_log', [])]


def by_site(w, site):
    return [deepcopy(_verified(entry)) for entry in w.get('residual_log', [])
            if entry['site'] == site]


def unclassified(w):
    return [deepcopy(_verified(entry)) for entry in w.get('residual_log', [])
            if entry['classified_as'] is None]
